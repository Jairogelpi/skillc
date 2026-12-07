//! Invocación registrada por el agente y sus capas de lenguaje.

use serde::{Deserialize, Serialize};

use super::{
    Diagnostic, DiagnosticKind, Dialect, Node, NodeKind, PayloadContent, Provenance,
    ProvenanceLevel, Severity, SourceSpan,
};

/// Índice de una capa dentro de [`InvocationInput::Script`].
///
/// *Newtype*: un `u32` con su propio tipo. Cuesta lo mismo que un `u32`, pero el compilador impide confundirlo
/// con otro número (una posición, un contador). `#[serde(transparent)]` lo serializa como el número.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(transparent)]
pub struct LayerId(pub u32);

/// Una invocación de herramienta de shell tal como la registró el agente.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Invocation {
    /// Identificador estable dentro del corpus.
    pub id: String,
    pub harness: String,
    pub location: TraceLocation,
    pub input: InvocationInput,
}

/// Dónde está la invocación en las trazas originales.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct TraceLocation {
    /// Corpus o captura, p. ej. `"skillsbench_v2"`.
    pub source: String,
    /// Trial, sesión o ejecución.
    pub unit: String,
    /// Posición del evento en la traza.
    pub event: u32,
}

/// Qué envió el agente.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "input", rename_all = "snake_case")]
pub enum InvocationInput {
    /// Un programa: una o más capas de lenguaje. `layers[0]` es la capa raíz; cada capa hija procede de un
    /// payload de una capa anterior.
    Script { layers: Vec<Layer> },
    /// Entrada a una sesión de terminal ya abierta (p. ej. `C-c` = Ctrl+C en `OpenHands`). **No** es un comando
    /// ejecutable, pero puede cambiar el estado de un proceso (interrumpirlo, responderle).
    Terminal(TerminalInput),
    /// La traza no conserva el comando.
    Unavailable { reason: UnavailableReason },
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct TerminalInput {
    pub text: String,
    pub provenance: Provenance,
    pub keys: Vec<TerminalKey>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum TerminalKey {
    /// Tecla con Control: `C-c` → `Control { key: 'c' }`.
    Control { key: char },
    /// Texto escrito en la sesión (puede ser la respuesta a un programa interactivo).
    Text { text: String },
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "reason", rename_all = "snake_case")]
pub enum UnavailableReason {
    /// El harness no registró el comando (Claude Code vía ACP en `SkillsBench`).
    NotRecorded,
    /// El título aplanó un comando multilínea y la estructura no se puede recuperar. Se conserva el texto con
    /// pérdida como evidencia, no como programa.
    Flattened { lossy_text: String },
}

/// Una capa de lenguaje: un texto, su lenguaje, de dónde sale y qué entendió el parser.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Layer {
    pub id: LayerId,
    pub dialect: Dialect,
    /// Texto de la capa. Los `SourceSpan` de esta capa se refieren a él.
    pub text: String,
    pub provenance: Provenance,
    pub syntax: LayerSyntax,
    pub diagnostics: Vec<Diagnostic>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "form", rename_all = "snake_case")]
pub enum LayerSyntax {
    /// bash, PowerShell o argv POSIX: árbol común.
    Shell { root: Node },
    /// Python: de momento solo un resumen; el análisis de Python pertenece a la IR semántica.
    Python(PythonSummary),
    /// No se ha analizado (lenguaje sin frontend o texto inutilizable).
    NotParsed,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct PythonSummary {
    /// Sentencias de nivel superior.
    pub statements: u32,
    /// Módulos importados en el nivel superior.
    pub imports: Vec<String>,
}

/// Calidad del análisis sintáctico de una capa. Se **calcula** a partir de los diagnósticos.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SyntaxStatus {
    /// Sin diagnósticos.
    Clean,
    /// Correcta tras normalizaciones registradas.
    Normalized,
    /// Hay partes sin representar con detalle (`Unsupported`, dialecto) o sin entender (errores).
    Partial,
    /// Sin analizar.
    NotParsed,
}

impl Layer {
    #[must_use]
    pub fn syntax_status(&self) -> SyntaxStatus {
        if matches!(self.syntax, LayerSyntax::NotParsed) {
            return SyntaxStatus::NotParsed;
        }
        match self.diagnostics.iter().map(|d| d.kind.severity()).max() {
            None => SyntaxStatus::Clean,
            Some(Severity::Info) => SyntaxStatus::Normalized,
            Some(Severity::Warning | Severity::Error) => SyntaxStatus::Partial,
        }
    }
}

/// Una invariante de la IR que no se cumple.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Violation {
    /// `InvocationInput::Script` sin capas.
    NoLayers,
    /// `layers[i].id != i`.
    LayerIdMismatch { index: usize, id: LayerId },
    /// Una capa deriva de sí misma o de una capa posterior (las capas forman un árbol hacia atrás).
    BadParent { layer: LayerId, parent: LayerId },
    /// Un payload apunta a una capa inexistente o anterior a la suya.
    BadPayloadLayer { layer: LayerId, target: LayerId },
    /// Un rango no es válido para el texto de su capa.
    BadSpan { layer: LayerId, span: SourceSpan },
    /// Un nodo `Unsupported` sin diagnóstico `Unsupported` que lo explique.
    UnexplainedUnsupported { layer: LayerId, span: SourceSpan },
}

impl Invocation {
    /// Las capas, si la invocación es un programa.
    #[must_use]
    pub fn layers(&self) -> &[Layer] {
        match &self.input {
            InvocationInput::Script { layers } => layers,
            InvocationInput::Terminal(_) | InvocationInput::Unavailable { .. } => &[],
        }
    }

    #[must_use]
    pub fn layer(&self, id: LayerId) -> Option<&Layer> {
        self.layers().get(id.0 as usize)
    }

    /// Nivel de procedencia efectivo de una capa: sigue las derivaciones hasta una capa con evidencia propia.
    /// `None` si la capa no existe o la cadena es inválida.
    #[must_use]
    pub fn provenance_level(&self, id: LayerId) -> Option<ProvenanceLevel> {
        let mut current = self.layer(id)?;
        // Las capas solo derivan de capas anteriores (ver `validate`), así que basta con `len` pasos.
        for _ in 0..=self.layers().len() {
            match &current.provenance {
                Provenance::Recorded { .. } => return Some(ProvenanceLevel::Recorded),
                Provenance::Reconstructed { .. } => return Some(ProvenanceLevel::Reconstructed),
                Provenance::Probable { .. } => return Some(ProvenanceLevel::Probable),
                Provenance::Derived { parent, .. } if *parent < current.id => {
                    current = self.layer(*parent)?;
                }
                Provenance::Derived { .. } => return None,
            }
        }
        None
    }

    /// Comprueba las invariantes que el sistema de tipos no puede expresar.
    #[must_use]
    pub fn validate(&self) -> Vec<Violation> {
        let mut violations = Vec::new();
        let InvocationInput::Script { layers } = &self.input else {
            return violations;
        };
        if layers.is_empty() {
            violations.push(Violation::NoLayers);
        }
        for (index, layer) in layers.iter().enumerate() {
            if layer.id.0 as usize != index {
                violations.push(Violation::LayerIdMismatch {
                    index,
                    id: layer.id,
                });
            }
            if let Provenance::Derived { parent, .. } = layer.provenance {
                if parent >= layer.id {
                    violations.push(Violation::BadParent {
                        layer: layer.id,
                        parent,
                    });
                }
            }
            let mut spans = Vec::new();
            spans.extend(layer.diagnostics.iter().filter_map(|d| d.span));
            if let LayerSyntax::Shell { root } = &layer.syntax {
                check_node(root, layer, layers.len(), &mut spans, &mut violations);
            }
            for span in spans {
                if span.slice(&layer.text).is_none() {
                    violations.push(Violation::BadSpan {
                        layer: layer.id,
                        span,
                    });
                }
            }
        }
        violations
    }
}

/// Recorre el árbol de una capa: reúne los rangos y comprueba payloads y nodos no soportados.
fn check_node(
    node: &Node,
    layer: &Layer,
    layer_count: usize,
    spans: &mut Vec<SourceSpan>,
    violations: &mut Vec<Violation>,
) {
    spans.push(node.span);
    let mut children: Vec<&Node> = Vec::new();
    match &node.kind {
        NodeKind::Command(command) => {
            spans.extend(command.words.iter().map(|w| w.span));
            spans.extend(command.assignments.iter().map(|a| a.span));
            spans.extend(command.redirections.iter().map(|r| r.span));
            for payload in &command.payloads {
                spans.push(payload.site);
                if let PayloadContent::Available { layer: target, .. } = payload.content {
                    if target <= layer.id || target.0 as usize >= layer_count {
                        violations.push(Violation::BadPayloadLayer {
                            layer: layer.id,
                            target,
                        });
                    }
                }
            }
        }
        NodeKind::Pipeline { stages: nodes }
        | NodeKind::Sequence { items: nodes }
        | NodeKind::Expression { nested: nodes } => children.extend(nodes),
        NodeKind::Unsupported { nested, .. } => {
            let explained = layer.diagnostics.iter().any(|d| {
                d.span
                    .is_some_and(|s| s.contains(node.span) || node.span.contains(s))
                    && matches!(d.kind, DiagnosticKind::Unsupported { .. })
            });
            if !explained {
                violations.push(Violation::UnexplainedUnsupported {
                    layer: layer.id,
                    span: node.span,
                });
            }
            children.extend(nested);
        }
        NodeKind::AndOr { left, right, .. } => children.extend([&**left, &**right]),
        NodeKind::Compound(compound) => {
            spans.extend(compound.redirections.iter().map(|r| r.span));
            children.extend(compound.clauses.iter().flat_map(|c| &c.body));
        }
    }
    for child in children {
        if !node.span.contains(child.span) {
            violations.push(Violation::BadSpan {
                layer: layer.id,
                span: child.span,
            });
        }
        check_node(child, layer, layer_count, spans, violations);
    }
}
