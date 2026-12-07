//! Análisis de comandos bash con tree-sitter-bash.
//!
//! Capas: (1) árbol concreto de tree-sitter; (2) **comandos simples** con argv estático (o marcado como dinámico)
//! y redirecciones atribuidas según la semántica de bash; (3) **payloads**: código de otro lenguaje que el comando
//! ejecuta o escribe (Python en `-c`, en un heredoc, en un script referenciado o escrito en un fichero).

use std::collections::HashMap;
use std::time::Instant;

use serde::Serialize;
use serde_json::{Value, json};
use tree_sitter::{Node, Parser};

use crate::micros;
use crate::tree::{health, text};

/// Nodos cuyo rango completo es texto literal o plantilla (sus hijos no tienen por qué cubrirlo entero).
const TEXTUAL: &[&str] = &[
    "heredoc_body",
    "string",
    "raw_string",
    "ansi_c_string",
    "translated_string",
    "word",
    "comment",
    "heredoc_content",
    "string_content",
    "regex",
    "extglob_pattern",
    "number",
    "heredoc_start",
    "heredoc_end",
];
/// Contextos estructurales que se registran para cada comando simple.
const CONTEXTS: &[&str] = &[
    "pipeline",
    "list",
    "subshell",
    "compound_statement",
    "for_statement",
    "c_style_for_statement",
    "while_statement",
    "if_statement",
    "case_statement",
    "command_substitution",
    "process_substitution",
    "function_definition",
    "negated_command",
    "heredoc_redirect",
];
/// Programas que ejecutan a otro programa (se "desenvuelven" para encontrar el programa efectivo).
const WRAPPERS: &[&str] = &[
    "timeout", "env", "sudo", "nohup", "time", "exec", "command", "nice", "stdbuf", "xargs",
];

#[derive(Debug, Serialize, Clone)]
pub struct Word {
    pub raw: String,
    /// Valor tras quitar comillas y escapes; `None` si depende de expansiones en tiempo de ejecución.
    pub value: Option<String>,
}

#[derive(Debug, Serialize, Clone)]
pub struct Heredoc {
    pub delimiter: String,
    /// Delimitador citado (`<<'EOF'`): el cuerpo es literal. Sin citar: bash expande `$x`, `$(...)`.
    pub quoted: bool,
    pub body: String,
    /// El cuerpo contiene expansiones que bash evaluaría (solo si no está citado).
    pub dynamic: bool,
}

#[derive(Debug, Serialize, Clone)]
pub struct Redirect {
    pub op: String,
    pub fd: Option<String>,
    pub target: Option<Word>,
    pub heredoc: Option<Heredoc>,
    /// La redirección colgaba de una lista/tubería y se reasignó al último comando (semántica de bash).
    pub reattached: bool,
}

#[derive(Debug, Serialize)]
pub struct SimpleCommand {
    pub name: Option<Word>,
    pub args: Vec<Word>,
    pub assignments: usize,
    pub redirects: Vec<Redirect>,
    pub context: Vec<String>,
    /// Índice (0 = nombre) del programa efectivo tras desenvolver `timeout`, `env`, `sudo`...
    pub effective_index: usize,
    pub effective_program: Option<String>,
    /// Correcciones aplicadas sobre el árbol de tree-sitter (cada una justificada por un defecto medido).
    pub normalizations: Vec<String>,
}

#[derive(Debug, Serialize)]
pub struct Payload {
    pub language: String,
    /// `inline_c`, `stdin_heredoc`, `stdin_herestring`, `stdin_file`, `stdin_pipe`, `script_ref`,
    /// `module_ref`, `file_write`, `nested_shell`.
    pub kind: String,
    pub code: Option<String>,
    pub dynamic: bool,
    pub path: Option<String>,
    pub command_index: usize,
}

pub fn new_parser() -> Parser {
    let mut parser = Parser::new();
    parser
        .set_language(&tree_sitter_bash::LANGUAGE.into())
        .expect("gramática bash");
    parser
}

pub fn analyze(parser: &mut Parser, src: &str) -> Value {
    let start = Instant::now();
    let tree = parser
        .parse(src, None)
        .expect("tree-sitter devuelve un árbol");
    let parse_us = micros(start);
    let start = Instant::now();
    let root = tree.root_node();
    let tree_health = health(root, src, TEXTUAL);
    let mut walker = Walker {
        src,
        commands: Vec::new(),
        by_node: HashMap::new(),
        group_redirects: 0,
    };
    walker.visit(root, &mut Vec::new());
    let payloads = extract_payloads(&walker.commands);
    let analysis_us = micros(start);
    json!({
        "parse_us": parse_us,
        "analysis_us": analysis_us,
        "health": tree_health,
        "commands": walker.commands,
        "group_redirects": walker.group_redirects,
        "payloads": payloads,
    })
}

struct Walker<'a> {
    src: &'a str,
    commands: Vec<SimpleCommand>,
    by_node: HashMap<usize, usize>,
    group_redirects: usize,
}

impl Walker<'_> {
    fn visit(&mut self, node: Node, ctx: &mut Vec<String>) {
        let pushed = CONTEXTS.contains(&node.kind());
        if pushed {
            ctx.push(node.kind().to_string());
        }
        if node.kind() == "command" {
            let index = self.commands.len();
            let cmd = self.simple_command(node, ctx);
            self.commands.push(cmd);
            self.by_node.insert(node.id(), index);
        }
        let mut cursor = node.walk();
        let children: Vec<Node> = node.children(&mut cursor).collect();
        for child in &children {
            self.visit(*child, ctx);
        }
        if node.kind() == "redirected_statement" {
            self.attach_redirects(node);
        }
        if pushed {
            ctx.pop();
        }
    }

    fn simple_command(&self, node: Node, ctx: &[String]) -> SimpleCommand {
        let mut name = None;
        let mut args = Vec::new();
        let mut assignments = 0;
        let mut redirects = Vec::new();
        let mut cursor = node.walk();
        for (i, child) in node.children(&mut cursor).enumerate() {
            let field = node.field_name_for_child(u32::try_from(i).unwrap_or(u32::MAX));
            match (field, child.kind()) {
                (Some("name"), _) => name = child.named_child(0).map(|w| self.word(w)),
                (Some("argument"), _) => args.push(self.word(child)),
                (Some("redirect"), _) => redirects.extend(self.redirects(child, false)),
                (_, "variable_assignment") => assignments += 1,
                _ => {}
            }
        }
        let argv: Vec<Option<String>> = name
            .iter()
            .chain(args.iter())
            .map(|w| w.value.clone())
            .collect();
        let effective_index = effective_program(&argv);
        let effective_program = argv
            .get(effective_index)
            .cloned()
            .flatten()
            .map(|p| basename(&p).to_string());
        SimpleCommand {
            name,
            args,
            assignments,
            redirects,
            context: ctx.to_vec(),
            effective_index,
            effective_program,
            normalizations: Vec::new(),
        }
    }

    /// Las redirecciones de un `redirected_statement` se aplican al comando que lo contiene. Si el cuerpo es una
    /// lista (`a && b`) o una tubería (`a | b`), tree-sitter cuelga la redirección de toda la estructura, pero en
    /// bash pertenece al **último** comando simple. Si el cuerpo es un grupo (`{ }`, `( )`, bucle), se aplica al grupo.
    fn attach_redirects(&mut self, node: Node) {
        let Some(body) = node.child_by_field_name("body") else {
            return;
        };
        let (target, reattached) = match body.kind() {
            "command" => (Some(body), false),
            "list" | "pipeline" | "negated_command" => (last_command(body), true),
            _ => (None, false),
        };
        let mut redirects = Vec::new();
        let mut cursor = node.walk();
        for (i, child) in node.children(&mut cursor).enumerate() {
            if node.field_name_for_child(u32::try_from(i).unwrap_or(u32::MAX)) == Some("redirect") {
                redirects.extend(self.redirects(child, reattached));
            }
        }
        // Defecto medido de tree-sitter-bash 0.25.1: un argumento `-` justo antes de una redirección
        // (`python3 - <<'PY'`, `pdftotext f - 2>/dev/null`) no aparece en ningún nodo.
        // Normalización acotada: solo si el hueco entre el cuerpo y la primera redirección es exactamente `-`.
        let first_redirect = {
            let mut c = node.walk();
            node.children(&mut c)
                .find(|n| n.kind().ends_with("_redirect"))
        };
        let dash_dropped = first_redirect.is_some_and(|h| {
            h.start_byte() >= body.end_byte()
                && self.src[body.end_byte()..h.start_byte()].trim() == "-"
        });
        match target.and_then(|t| self.by_node.get(&t.id()).copied()) {
            Some(index) => {
                let cmd = &mut self.commands[index];
                if dash_dropped {
                    cmd.args.push(Word {
                        raw: "-".into(),
                        value: Some("-".into()),
                    });
                    cmd.normalizations
                        .push("restored_dash_before_redirect".into());
                }
                if reattached {
                    cmd.normalizations
                        .push("redirect_reattached_to_last_command".into());
                }
                cmd.redirects.extend(redirects);
            }
            None => self.group_redirects += redirects.len(),
        }
    }

    /// Una redirección; un heredoc puede llevar dentro más redirecciones (`<<'PY' > out.txt 2>&1`).
    fn redirects(&self, node: Node, reattached: bool) -> Vec<Redirect> {
        let mut out = Vec::new();
        match node.kind() {
            "file_redirect" => {
                let mut op = String::new();
                let mut fd = None;
                let mut target = None;
                let mut cursor = node.walk();
                for (i, child) in node.children(&mut cursor).enumerate() {
                    match node.field_name_for_child(u32::try_from(i).unwrap_or(u32::MAX)) {
                        Some("descriptor") => fd = Some(text(child, self.src).to_string()),
                        Some("destination") => target = Some(self.word(child)),
                        _ if !child.is_named() => op.push_str(text(child, self.src)),
                        _ => {}
                    }
                }
                out.push(Redirect {
                    op,
                    fd,
                    target,
                    heredoc: None,
                    reattached,
                });
            }
            "herestring_redirect" => {
                let target = node.named_child(0).map(|w| self.word(w));
                out.push(Redirect {
                    op: "<<<".into(),
                    fd: None,
                    target,
                    heredoc: None,
                    reattached,
                });
            }
            "heredoc_redirect" => {
                let mut delimiter = String::new();
                let mut quoted = false;
                let mut body = String::new();
                let mut dynamic = false;
                let mut op = "<<".to_string();
                let mut nested = Vec::new();
                let mut cursor = node.walk();
                for child in node.children(&mut cursor) {
                    match child.kind() {
                        "<<" | "<<-" => op = child.kind().to_string(),
                        "heredoc_start" => {
                            let raw = text(child, self.src);
                            quoted = raw.contains(['\'', '"', '\\']);
                            delimiter = raw.trim_matches(['\'', '"', '\\']).to_string();
                        }
                        "heredoc_body" => {
                            body = text(child, self.src).to_string();
                            let mut c = child.walk();
                            dynamic = !quoted
                                && child
                                    .named_children(&mut c)
                                    .any(|n| n.kind() != "heredoc_content");
                        }
                        "file_redirect" | "herestring_redirect" => {
                            nested.extend(self.redirects(child, reattached))
                        }
                        _ => {}
                    }
                }
                if !quoted {
                    body = unescape_heredoc(&body);
                }
                out.push(Redirect {
                    op,
                    fd: None,
                    target: None,
                    heredoc: Some(Heredoc {
                        delimiter,
                        quoted,
                        body,
                        dynamic,
                    }),
                    reattached,
                });
                out.extend(nested);
            }
            _ => {}
        }
        out
    }

    /// Valor estático de una palabra de shell, o `None` si depende de expansiones.
    fn word(&self, node: Node) -> Word {
        Word {
            raw: text(node, self.src).to_string(),
            value: self.value(node),
        }
    }

    fn value(&self, node: Node) -> Option<String> {
        let raw = text(node, self.src);
        match node.kind() {
            "word" | "number" => Some(unescape_unquoted(raw)),
            "raw_string" => Some(raw[1..raw.len() - 1].to_string()),
            // `$'...'`: texto estático con escapes al estilo C (`\n` es un salto de línea).
            "ansi_c_string" => Some(decode_ansi_c(&raw[2..raw.len() - 1])),
            "string" => {
                // tree-sitter-bash parte el contenido en trozos `string_content` y deja los saltos de línea en los
                // huecos ENTRE hijos (sin nodo). Hay que conservar esos huecos: también son contenido literal.
                let mut out = String::new();
                let mut previous_end = node.start_byte() + 1;
                let mut cursor = node.walk();
                for child in node.children(&mut cursor) {
                    if child.start_byte() > previous_end {
                        out.push_str(&unescape_double_quoted(
                            &self.src[previous_end..child.start_byte()],
                        ));
                    }
                    match child.kind() {
                        "string_content" => {
                            out.push_str(&unescape_double_quoted(text(child, self.src)))
                        }
                        "\"" => {}
                        _ => return None,
                    }
                    previous_end = previous_end.max(child.end_byte());
                }
                Some(out)
            }
            "concatenation" => {
                let mut out = String::new();
                let mut cursor = node.walk();
                for child in node.children(&mut cursor) {
                    out.push_str(&self.value(child)?);
                }
                Some(out)
            }
            _ => None,
        }
    }
}

fn last_command(node: Node) -> Option<Node> {
    match node.kind() {
        "command" => Some(node),
        "list" | "pipeline" | "negated_command" => {
            let count = u32::try_from(node.named_child_count()).unwrap_or(u32::MAX);
            (0..count)
                .rev()
                .filter_map(|i| node.named_child(i))
                .find_map(last_command)
        }
        _ => None,
    }
}

fn basename(path: &str) -> &str {
    path.rsplit(['/', '\\']).next().unwrap_or(path)
}

/// Salta envoltorios (`timeout 60 python3 x.py` → `python3`) y sus opciones.
fn effective_program(argv: &[Option<String>]) -> usize {
    let mut i = 0;
    while let Some(Some(word)) = argv.get(i) {
        let program = basename(word);
        if !WRAPPERS.contains(&program) {
            break;
        }
        i += 1;
        let mut positional_skipped = program != "timeout";
        while let Some(Some(next)) = argv.get(i) {
            let option_with_value = matches!(
                next.as_str(),
                "-n" | "-s" | "-k" | "-u" | "--signal" | "--kill-after"
            );
            if next.starts_with('-') {
                i += if option_with_value { 2 } else { 1 };
            } else if program == "env" && next.contains('=') {
                i += 1;
            } else if !positional_skipped {
                positional_skipped = true; // duración de `timeout`
                i += 1;
            } else {
                break;
            }
        }
    }
    i
}

fn unescape_unquoted(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    let mut chars = s.chars();
    while let Some(c) = chars.next() {
        if c == '\\' {
            match chars.next() {
                Some('\n') | None => {}
                Some(n) => out.push(n),
            }
        } else {
            out.push(c);
        }
    }
    out
}

/// Dentro de comillas dobles, `\` solo escapa `$`, `` ` ``, `"`, `\` y el salto de línea.
fn unescape_double_quoted(s: &str) -> String {
    unescape_selected(s, &['$', '`', '"', '\\'])
}

/// En un heredoc sin citar, `\` escapa `$`, `` ` ``, `\` y el salto de línea (no `"`).
fn unescape_heredoc(s: &str) -> String {
    unescape_selected(s, &['$', '`', '\\'])
}

fn unescape_selected(s: &str, escapable: &[char]) -> String {
    let mut out = String::with_capacity(s.len());
    let mut chars = s.chars().peekable();
    while let Some(c) = chars.next() {
        if c == '\\' {
            match chars.peek() {
                Some('\n') => {
                    chars.next();
                }
                Some(n) if escapable.contains(n) => {
                    out.push(*n);
                    chars.next();
                }
                _ => out.push(c),
            }
        } else {
            out.push(c);
        }
    }
    out
}

/// Escapes de `$'...'` (manual de bash, «ANSI-C Quoting»).
fn decode_ansi_c(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    let mut chars = s.chars().peekable();
    while let Some(c) = chars.next() {
        if c != '\\' {
            out.push(c);
            continue;
        }
        let Some(e) = chars.next() else {
            out.push('\\');
            break;
        };
        let simple = match e {
            'a' => Some('\x07'),
            'b' => Some('\x08'),
            'e' | 'E' => Some('\x1b'),
            'f' => Some('\x0c'),
            'n' => Some('\n'),
            'r' => Some('\r'),
            't' => Some('\t'),
            'v' => Some('\x0b'),
            '\\' | '\'' | '"' | '?' => Some(e),
            _ => None,
        };
        if let Some(ch) = simple {
            out.push(ch);
            continue;
        }
        let (radix, max) = match e {
            '0'..='7' => (8, 3),
            'x' => (16, 2),
            'u' => (16, 4),
            'U' => (16, 8),
            _ => {
                out.push('\\');
                out.push(e);
                continue;
            }
        };
        let mut digits = String::new();
        if radix == 8 {
            digits.push(e);
        }
        while digits.len() < max && chars.peek().is_some_and(|d| d.is_digit(radix)) {
            digits.push(chars.next().unwrap_or_default());
        }
        match u32::from_str_radix(&digits, radix)
            .ok()
            .and_then(char::from_u32)
        {
            Some(ch) if !digits.is_empty() => out.push(ch),
            _ => {
                out.push('\\');
                out.push(e);
            }
        }
    }
    out
}

fn is_python(program: &str) -> bool {
    let rest = program.strip_prefix("python").unwrap_or("x");
    rest.is_empty() || rest.chars().all(|c| c.is_ascii_digit() || c == '.')
}

fn language_of(path: &str) -> &'static str {
    match path.rsplit('.').next() {
        Some("py") => "python",
        Some("sh" | "bash") => "bash",
        Some("json") => "json",
        _ => "other",
    }
}

fn extract_payloads(commands: &[SimpleCommand]) -> Vec<Payload> {
    let mut out = Vec::new();
    for (index, cmd) in commands.iter().enumerate() {
        let words: Vec<&Word> = cmd.name.iter().chain(cmd.args.iter()).collect();
        let Some(program) = cmd.effective_program.as_deref() else {
            continue;
        };
        let rest = &words[(cmd.effective_index + 1).min(words.len())..];
        let heredoc = cmd.redirects.iter().find_map(|r| r.heredoc.as_ref());
        let output_file = cmd
            .redirects
            .iter()
            .find(|r| r.op.starts_with('>') && r.fd.is_none() && r.op != ">&");
        if is_python(program) {
            out.push(python_payload(index, cmd, rest, heredoc));
        } else if matches!(program, "bash" | "sh" | "zsh")
            && rest.first().and_then(|w| w.value.as_deref()) == Some("-c")
        {
            let code = rest.get(1);
            out.push(Payload {
                language: "bash".into(),
                kind: "nested_shell".into(),
                code: code.and_then(|w| w.value.clone().or(Some(w.raw.clone()))),
                dynamic: code.is_none_or(|w| w.value.is_none()),
                path: None,
                command_index: index,
            });
        } else if let (Some(h), "cat" | "tee") = (heredoc, program) {
            let path = if program == "tee" {
                rest.iter()
                    .find(|w| !w.raw.starts_with('-'))
                    .and_then(|w| w.value.clone())
            } else {
                output_file
                    .and_then(|r| r.target.as_ref())
                    .and_then(|t| t.value.clone())
            };
            if let Some(path) = path {
                out.push(Payload {
                    language: language_of(&path).into(),
                    kind: "file_write".into(),
                    code: Some(h.body.clone()),
                    dynamic: h.dynamic,
                    path: Some(path),
                    command_index: index,
                });
            }
        }
    }
    out
}

fn python_payload(
    index: usize,
    cmd: &SimpleCommand,
    rest: &[&Word],
    heredoc: Option<&Heredoc>,
) -> Payload {
    let make = |kind: &str, code: Option<String>, dynamic: bool, path: Option<String>| Payload {
        language: "python".into(),
        kind: kind.into(),
        code,
        dynamic,
        path,
        command_index: index,
    };
    let mut i = 0;
    while let Some(word) = rest.get(i) {
        let Some(value) = word.value.as_deref() else {
            return make("script_ref", None, true, Some(word.raw.clone()));
        };
        match value {
            "-c" => {
                let code = rest.get(i + 1);
                return make(
                    "inline_c",
                    code.map(|w| w.value.clone().unwrap_or_else(|| w.raw.clone())),
                    code.is_none_or(|w| w.value.is_none()),
                    None,
                );
            }
            "-m" => {
                return make(
                    "module_ref",
                    None,
                    false,
                    rest.get(i + 1).map(|w| w.raw.clone()),
                );
            }
            "-" => break,
            "-W" | "-X" => i += 2,
            v if v.starts_with('-') => i += 1,
            v => return make("script_ref", None, false, Some(v.to_string())),
        }
    }
    // Sin script: el programa se lee de stdin.
    if let Some(h) = heredoc {
        return make("stdin_heredoc", Some(h.body.clone()), h.dynamic, None);
    }
    if let Some(r) = cmd.redirects.iter().find(|r| r.op == "<<<") {
        let t = r.target.as_ref();
        return make(
            "stdin_herestring",
            t.and_then(|w| w.value.clone()),
            t.is_none_or(|w| w.value.is_none()),
            None,
        );
    }
    if let Some(r) = cmd.redirects.iter().find(|r| r.op == "<") {
        return make(
            "stdin_file",
            None,
            false,
            r.target.as_ref().map(|t| t.raw.clone()),
        );
    }
    make("stdin_pipe", None, false, None)
}
