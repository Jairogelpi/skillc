//! Árbol sintáctico común a bash, PowerShell y la capa de argv POSIX.
//!
//! Tipos **recursivos**: un nodo contiene otros nodos. Un tipo de Rust debe tener un tamaño conocido en
//! compilación; si `NodeKind::AndOr` contuviera dos `Node` directamente, el tamaño de `Node` dependería de sí
//! mismo y sería infinito. La solución es la **indirección**: guardar los hijos en el montón y conservar en el
//! nodo solo un puntero de tamaño fijo.
//!
//! - `Box<Node>`: un puntero **propietario** a un único hijo (8 bytes). Al destruir el padre se destruye el hijo.
//! - `Vec<Node>`: también guarda sus elementos en el montón, así que no necesita `Box` (24 bytes: puntero,
//!   longitud y capacidad).

use serde::{Deserialize, Serialize};

use super::{Language, LayerId, SourceSpan};

/// Un nodo: su posición en el texto de la capa y qué es.
///
/// Patrón *struct + enum de tipo* (el que usa `rustc` para `Expr { kind, span }`): el `span` que comparten
/// todos los nodos se escribe una sola vez en lugar de repetirse en cada variante.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Node {
    pub span: SourceSpan,
    pub kind: NodeKind,
}

/// Qué es un nodo. Las variantes cubren lo observado en el corpus (inventario de E1.04.02.03.01); el resto se
/// conserva como [`NodeKind::Unsupported`], sin perder los comandos que contenga.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum NodeKind {
    /// Comando simple: `python3 - <<'PY'`, `Get-Content x`.
    Command(Command),
    /// `a | b | c`: las etapas se ejecutan a la vez, la salida de cada una alimenta a la siguiente.
    Pipeline { stages: Vec<Node> },
    /// `a && b` / `a || b`. Binario y asociativo por la izquierda, como en bash: `a && b || c` es
    /// `(a && b) || c`. `|` liga más fuerte: `a && b | c` es `a && (b | c)`.
    AndOr {
        op: AndOrOp,
        left: Box<Node>,
        right: Box<Node>,
    },
    /// Sentencias separadas por `;` o saltos de línea: se ejecutan una tras otra, sin condición.
    Sequence { items: Vec<Node> },
    /// Construcción con cuerpo: subshell, `{ }`, bucles, `if`, `case`.
    Compound(Compound),
    /// Expresión de PowerShell que no es un comando (asignación, `[System.IO.File]::WriteAllText(…)`). Puede
    /// tener efectos; la IR conserva su texto (por el `span`) y los comandos o bloques que contenga.
    Expression { nested: Vec<Node> },
    /// Construcción que la IR aún no representa. Conserva los nodos ejecutables que se encontraron dentro para
    /// que ningún comando desaparezca en silencio; va acompañada de un diagnóstico `Unsupported`.
    Unsupported {
        construct: String,
        nested: Vec<Node>,
    },
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum AndOrOp {
    /// `&&`: `right` se ejecuta si `left` termina con éxito.
    And,
    /// `||`: `right` se ejecuta si `left` falla.
    Or,
}

/// Comando simple.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Command {
    /// `VAR=valor` delante del comando (o solos, si no hay palabras).
    pub assignments: Vec<Assignment>,
    /// argv **sintáctico**: `words[0]` es el nombre del comando. No se desenvuelven envoltorios
    /// (`timeout 60 python3`): eso es conocimiento de programas, no sintaxis.
    pub words: Vec<Word>,
    /// En bash, las redirecciones solo pertenecen a comandos simples y compuestos, nunca a una lista o tubería.
    /// Por eso solo `Command` y `Compound` tienen este campo: la IR no puede representar el defecto de
    /// tree-sitter que las cuelga de una lista; hay que normalizar.
    pub redirections: Vec<Redirection>,
    /// Código de otro lenguaje que este comando recibe o escribe.
    pub payloads: Vec<Payload>,
}

impl Command {
    /// El nombre del comando, si existe (un comando puede ser solo asignaciones).
    #[must_use]
    pub fn name(&self) -> Option<&Word> {
        self.words.first()
    }

    /// El argv completo si todas las palabras son estáticas; `None` si alguna depende de la ejecución.
    #[must_use]
    pub fn static_argv(&self) -> Option<Vec<String>> {
        self.words.iter().map(Word::static_value).collect()
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Assignment {
    pub span: SourceSpan,
    pub name: String,
    pub value: Option<Word>,
}

/// Una palabra (argumento) del shell: una o varias partes concatenadas (`"$dir"/out.json` son tres).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Word {
    pub span: SourceSpan,
    pub parts: Vec<WordPart>,
}

impl Word {
    /// Palabra literal sin comillas: útil para construir IR a mano en pruebas.
    #[must_use]
    pub fn literal(span: SourceSpan, text: &str) -> Self {
        Self {
            span,
            parts: vec![WordPart::Literal {
                text: text.to_string(),
                quoting: Quoting::Unquoted,
            }],
        }
    }

    /// El valor de la palabra si se conoce sin ejecutar nada (solo partes literales).
    #[must_use]
    pub fn static_value(&self) -> Option<String> {
        self.parts
            .iter()
            .map(|part| match part {
                WordPart::Literal { text, .. } => Some(text.as_str()),
                _ => None,
            })
            .collect()
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "part", rename_all = "snake_case")]
pub enum WordPart {
    /// Texto ya sin comillas ni escapes.
    Literal { text: String, quoting: Quoting },
    /// `$x`, `${x}`, `$env:HOME`: valor conocido solo al ejecutar.
    Parameter { name: String, quoting: Quoting },
    /// `$(…)` (bash) o `$(…)`/`@(…)` (PowerShell): **se ejecuta** al expandir la palabra.
    CommandSubstitution { body: Vec<Node>, quoting: Quoting },
    /// Bloque de PowerShell `{ … }` pasado como argumento (p. ej. a `ForEach-Object`): el comando que lo
    /// recibe puede ejecutarlo cero o más veces.
    Block { body: Vec<Node> },
    /// Patrón sin comillas (`*.csv`): se expande con los ficheros que existan al ejecutar.
    Glob { pattern: String },
    /// Expansión que la IR no modela (aritmética, `~`…): valor desconocido.
    Opaque { construct: String },
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Quoting {
    Unquoted,
    Single,
    Double,
    AnsiC,
}

/// Redirección de entrada/salida.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Redirection {
    pub span: SourceSpan,
    /// Descriptor explícito (`2>`); `None` para el implícito (0 para entrada, 1 para salida).
    pub fd: Option<u32>,
    pub kind: RedirectionKind,
}

/// Cada forma lleva solo los datos que tienen sentido para ella: un heredoc no tiene «fichero destino».
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "form", rename_all = "snake_case")]
pub enum RedirectionKind {
    /// `<`, `>`, `>>`, `&>`… sobre un fichero.
    File { op: FileOp, target: Word },
    /// `2>&1`, `<&3`: copia un descriptor en otro.
    Duplicate { target: Word },
    /// `<<EOF … EOF`: el cuerpo es la entrada estándar.
    Heredoc(Heredoc),
    /// `<<< texto`.
    HereString { text: Word },
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum FileOp {
    /// `<`
    Read,
    /// `>`
    Write,
    /// `>>`
    Append,
    /// `&>` (bash) o `*>` (PowerShell): todas las salidas.
    WriteAll,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Heredoc {
    pub delimiter: String,
    /// `<<'EOF'`: el cuerpo es literal. Sin comillas, el shell expande `$x` y `$(…)` dentro del cuerpo.
    pub quoted: bool,
    /// Posición del cuerpo en el texto de la capa.
    pub body: SourceSpan,
}

/// Construcción con cuerpo.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Compound {
    pub kind: CompoundKind,
    pub clauses: Vec<Clause>,
    pub redirections: Vec<Redirection>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "construct", rename_all = "snake_case")]
pub enum CompoundKind {
    /// `( … )`: se ejecuta en un proceso hijo; sus cambios de directorio o variables no salen.
    Subshell,
    /// `{ …; }`: agrupa en el mismo proceso.
    Brace,
    /// `for x in a b c` (bash) o `foreach ($x in $xs)` (PowerShell).
    For {
        variable: Option<String>,
        items: Vec<Word>,
    },
    While,
    If,
    Case {
        subject: Word,
    },
}

/// Una parte de una construcción compuesta y el papel que cumple.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Clause {
    pub role: ClauseRole,
    pub body: Vec<Node>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "role", rename_all = "snake_case")]
pub enum ClauseRole {
    /// Se ejecuta al menos una vez y decide si se ejecuta el cuerpo (`while`, `if`/`elif`).
    Condition,
    /// Se ejecuta cero, una o varias veces.
    Body,
    /// `else`.
    Else,
    /// Rama de un `case` con sus patrones.
    CaseArm { patterns: Vec<Word> },
}

/// Código de otro lenguaje que un comando recibe (para ejecutar) o escribe (en un fichero).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Payload {
    /// Fragmento del comando de donde sale (la palabra `-c '…'`, el heredoc, la ruta del script).
    pub site: SourceSpan,
    pub language: Language,
    pub kind: PayloadKind,
    pub content: PayloadContent,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum PayloadKind {
    /// `python3 -c '<código>'`, `powershell.exe -Command '<código>'`, `bash -c '<código>'`.
    InlineArgument { flag: String },
    /// Heredoc enviado a la entrada estándar de un intérprete.
    StdinHeredoc,
    /// Here-string enviado a la entrada estándar.
    StdinHereString,
    /// `python3 < script.py`.
    StdinFile { path: Word },
    /// `… | python3`: el código lo produce otro comando al ejecutar.
    StdinPipe,
    /// `python3 script.py`: referencia a un fichero.
    ScriptFile { path: Word },
    /// `python3 -m modulo`.
    Module { name: String },
    /// `cat > x.py <<EOF … EOF`: código **escrito**, no ejecutado en esta invocación.
    FileWrite { path: Word },
}

/// ¿Tenemos el código del payload?
///
/// Una referencia a un script cuyo contenido no está en la traza es `Absent`: no tiene capa y, por tanto, no
/// puede analizarse como si fuera un programa conocido.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "state", rename_all = "snake_case")]
pub enum PayloadContent {
    Available {
        layer: LayerId,
        /// El texto contiene expansiones del shell (`$x` en un heredoc sin comillas): es una plantilla cuyo
        /// valor final solo se conoce al ejecutar.
        dynamic: bool,
    },
    Absent {
        reason: AbsenceReason,
    },
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum AbsenceReason {
    /// El fichero o módulo existe fuera de la traza.
    NotInTrace,
    /// Lo produce otro comando al ejecutar (tubería).
    ProducedAtRuntime,
    /// La referencia misma es dinámica (`python3 "$script"`).
    DynamicReference,
}

impl Node {
    /// Todos los comandos simples del subárbol, en orden de aparición, **incluidos** los que están dentro de
    /// sustituciones, bloques, construcciones compuestas, expresiones y nodos no soportados.
    ///
    /// El parámetro de vida `'a` indica que las referencias devueltas viven tanto como el árbol: el árbol no
    /// se copia.
    #[must_use]
    pub fn commands(&self) -> Vec<&Command> {
        let mut out = Vec::new();
        self.collect_commands(&mut out);
        out
    }

    fn collect_commands<'a>(&'a self, out: &mut Vec<&'a Command>) {
        match &self.kind {
            NodeKind::Command(command) => {
                // El comando se ejecuta después de expandir sus palabras, pero aparece antes en el texto.
                out.push(command);
                for word in command.assignments.iter().filter_map(|a| a.value.as_ref()) {
                    word.collect_commands(out);
                }
                for word in &command.words {
                    word.collect_commands(out);
                }
                collect_redirections(&command.redirections, out);
            }
            NodeKind::Pipeline { stages: nodes }
            | NodeKind::Sequence { items: nodes }
            | NodeKind::Expression { nested: nodes }
            | NodeKind::Unsupported { nested: nodes, .. } => {
                for node in nodes {
                    node.collect_commands(out);
                }
            }
            NodeKind::AndOr { left, right, .. } => {
                left.collect_commands(out);
                right.collect_commands(out);
            }
            NodeKind::Compound(compound) => {
                match &compound.kind {
                    CompoundKind::For { items, .. } => {
                        for word in items {
                            word.collect_commands(out);
                        }
                    }
                    CompoundKind::Case { subject } => subject.collect_commands(out),
                    CompoundKind::Subshell
                    | CompoundKind::Brace
                    | CompoundKind::While
                    | CompoundKind::If => {}
                }
                for clause in &compound.clauses {
                    if let ClauseRole::CaseArm { patterns } = &clause.role {
                        for word in patterns {
                            word.collect_commands(out);
                        }
                    }
                    for node in &clause.body {
                        node.collect_commands(out);
                    }
                }
                collect_redirections(&compound.redirections, out);
            }
        }
    }
}

fn collect_redirections<'a>(redirections: &'a [Redirection], out: &mut Vec<&'a Command>) {
    for redirection in redirections {
        match &redirection.kind {
            RedirectionKind::File { target: word, .. }
            | RedirectionKind::Duplicate { target: word }
            | RedirectionKind::HereString { text: word } => word.collect_commands(out),
            // El cuerpo de un heredoc sin comillas puede contener `$(…)`; la IR aún no lo descompone (diagnóstico
            // `Unsupported` cuando aparezca).
            RedirectionKind::Heredoc(_) => {}
        }
    }
}

impl Word {
    fn collect_commands<'a>(&'a self, out: &mut Vec<&'a Command>) {
        for part in &self.parts {
            if let WordPart::CommandSubstitution { body, .. } | WordPart::Block { body } = part {
                for node in body {
                    node.collect_commands(out);
                }
            }
        }
    }
}
