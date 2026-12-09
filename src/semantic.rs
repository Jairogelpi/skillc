//! Análisis semántico inicial de archivos `SKILL.md` (C5.01).
//!
//! Transforma un `SKILL.md` en lenguaje natural en un modelo semántico estructurado e
//! inspeccionable (`SemanticSkillModel`), preservando en cada elemento:
//! - evidencia textual exacta (`SourceSpan`: líneas, bytes y extracto);
//! - procedencia (`Explicit`, `Inferred`, `Unknown`);
//! - separación entre instrucciones operativas, restricciones globales/locales,
//!   flujo de control, recursos, ejemplos y ambigüedades pendientes de Nivel 3 neuronal.
//!
//! Principio de seguridad: ninguna ambigüedad ni texto libre se interpreta jamás como
//! permiso explícito para ejecutar efectos externos.

pub mod analyzer;

#[cfg(test)]
mod tests;

use std::collections::BTreeMap;
use std::path::PathBuf;

use serde::{Deserialize, Serialize};

use crate::registry::Effect;

/// Versión del esquema JSON emitido por el analizador semántico.
pub const SEMANTIC_SCHEMA_VERSION: &str = "skillc-semantic-v1";

/// Evidencia textual exacta dentro del archivo `SKILL.md` original.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SourceSpan {
    /// Línea inicial (base 1, inclusiva).
    pub start_line: usize,
    /// Línea final (base 1, inclusiva).
    pub end_line: usize,
    /// Desplazamiento inicial en bytes UTF-8.
    pub start_byte: usize,
    /// Desplazamiento final en bytes UTF-8 (exclusivo).
    pub end_byte: usize,
    /// Extracto textual literal (recortado para inspección legible).
    pub excerpt: String,
}

/// Procedencia epistémica de un elemento extraído del `SKILL.md`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SemanticProvenance {
    /// Declarado explícitamente en el texto o estructura del documento.
    Explicit,
    /// Inferido por una regla local determinista (Nivel 2) a partir del texto.
    Inferred,
    /// No determinable de forma fiable sin resolución neuronal o humana.
    Unknown,
}

/// Metadatos del archivo `SKILL.md` fuente y su directorio contenedor.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SkillSource {
    /// Ruta del archivo `SKILL.md` analizado.
    pub path: PathBuf,
    /// Identificador de la habilidad (frontmatter `name` o nombre del directorio padre).
    pub skill_id: String,
    /// Huella SHA-256 del contenido exacto de `SKILL.md`.
    pub sha256: String,
    /// Título principal (`# ...`) si existe.
    pub title: Option<String>,
    /// Pares clave-valor simples del frontmatter YAML.
    pub frontmatter: BTreeMap<String, String>,
    /// Herramientas declaradas en frontmatter (`allowed-tools`), informativas (no conceden permisos).
    pub declared_allowed_tools: Vec<String>,
    /// Archivos hermanos presentes en el directorio de la habilidad (rutas relativas POSIX).
    pub sibling_files: Vec<String>,
}

/// Objetivo declarado o inferido de la habilidad.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Objective {
    pub id: String,
    pub text: String,
    pub provenance: SemanticProvenance,
    pub span: SourceSpan,
}

/// Papel documental de un bloque extraído del `SKILL.md`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum InstructionKind {
    /// Instrucción operativa o paso ejecutable del procedimiento.
    Operational,
    /// Ejemplo ilustrativo (no debe ejecutarse ni tratarse como requisito productivo).
    Example,
    /// Documentación contextual, motivación o referencia general.
    Documentation,
}

/// Naturaleza operativa preliminar (independiente del ejecutor concreto `X0–X5`).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum OperationNature {
    Execute,
    Decide,
    Generate,
    Unknown,
}

/// Instrucción o bloque semántico interpretado con evidencia textual.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SemanticInstruction {
    pub id: String,
    pub section_path: Vec<String>,
    pub order: usize,
    pub kind: InstructionKind,
    pub nature: OperationNature,
    pub text: String,
    pub code_language: Option<String>,
    pub provenance: SemanticProvenance,
    pub span: SourceSpan,
}

/// Fuerza normativa de una restricción.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ConstraintKind {
    /// Requisito obligatorio (`must`, `always`, `required`, `only if`).
    Mandatory,
    /// Prohibición explícita (`never`, `do not`, `avoid`, `no modifiques`).
    Prohibition,
    /// Preferencia o recomendación (`prefer`, `recommended`, `should`).
    Preference,
}

/// Alcance de la restricción dentro de la habilidad.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ConstraintScope {
    /// Afecta a todo el procedimiento (p. ej., "No modifiques los originales").
    Global,
    /// Afecta a un paso o sección concreta.
    Local,
}

/// Restricción o regla normativa extraída del `SKILL.md`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Constraint {
    pub id: String,
    pub kind: ConstraintKind,
    pub scope: ConstraintScope,
    pub text: String,
    /// Efectos potencialmente restringidos o mencionados (informativos; nunca conceden permisos).
    pub affected_effects: Vec<Effect>,
    pub provenance: SemanticProvenance,
    pub span: SourceSpan,
}

/// Tipo de relación de flujo de control identificada.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ControlFlowKind {
    Conditional,
    Iteration,
    ExceptionHandling,
}

/// Indicio de flujo de control (condiciones, iteraciones, manejo de errores/escalados).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ControlFlowHint {
    pub id: String,
    pub kind: ControlFlowKind,
    pub condition_or_trigger: String,
    pub section_path: Vec<String>,
    pub provenance: SemanticProvenance,
    pub span: SourceSpan,
}

/// Tipo de recurso mencionado en el `SKILL.md`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ResourceKind {
    Script,
    File,
    Tool,
    Command,
    Url,
}

/// Referencia a un script, archivo, librería, comando o URL mencionado en `SKILL.md`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ResourceReference {
    pub kind: ResourceKind,
    pub target: String,
    pub exists_in_skill_dir: bool,
    pub provenance: SemanticProvenance,
    pub span: SourceSpan,
}

/// Ambigüedad o hueco semántico reconocido explícitamente.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Ambiguity {
    pub id: String,
    pub reason: String,
    pub needs_neural_resolution: bool,
    pub span: SourceSpan,
}

/// Resumen cuantitativo del análisis semántico.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct AnalysisSummary {
    pub total_sections: usize,
    pub operational_instructions: usize,
    pub example_blocks: usize,
    pub documentation_blocks: usize,
    pub global_constraints: usize,
    pub local_constraints: usize,
    pub control_flow_hints: usize,
    pub resources_found: usize,
    pub existing_sibling_resources: usize,
    pub ambiguities: usize,
    pub neural_resolution_required: bool,
}

/// Representación semántica completa de un archivo `SKILL.md` (emite `semantic.json`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SemanticSkillModel {
    pub schema_version: String,
    /// Nivel máximo aplicado (`level1_structural_and_level2_local` o `level3_neural_assisted`).
    pub analyzer_level: String,
    pub source: SkillSource,
    pub objectives: Vec<Objective>,
    pub instructions: Vec<SemanticInstruction>,
    pub constraints: Vec<Constraint>,
    pub control_flow: Vec<ControlFlowHint>,
    pub resources: Vec<ResourceReference>,
    pub ambiguities: Vec<Ambiguity>,
    pub summary: AnalysisSummary,
}

/// Errores del analizador semántico.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SemanticError {
    /// Error leyendo el archivo `SKILL.md` o su directorio.
    Io(String),
    /// El archivo `SKILL.md` está vacío o no contiene texto útil.
    EmptyDocument(String),
    /// El resolvedor neuronal de Nivel 3 no está configurado o no está disponible.
    NeuralResolverUnavailable(String),
    /// Error devuelto por un proveedor neuronal de Nivel 3.
    NeuralResolutionFailed(String),
}

impl std::fmt::Display for SemanticError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Io(e) => write!(f, "error de E/S al analizar SKILL.md: {e}"),
            Self::EmptyDocument(p) => write!(f, "SKILL.md vacío o sin contenido: {p}"),
            Self::NeuralResolverUnavailable(msg) => {
                write!(f, "resolvedor neuronal Nivel 3 no disponible: {msg}")
            }
            Self::NeuralResolutionFailed(msg) => {
                write!(f, "fallo en resolución neuronal Nivel 3: {msg}")
            }
        }
    }
}

impl std::error::Error for SemanticError {}

/// Parche estructurado propuesto por un resolvedor neuronal de Nivel 3.
///
/// Toda propuesta del Nivel 3 permanece marcada como `SemanticProvenance::Inferred`
/// y jamás puede conceder permisos de `RuntimePolicy` ni inventar garantías empíricas.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct NeuralResolutionPatch {
    pub provider: String,
    pub resolved_ambiguity_ids: Vec<String>,
    pub refined_instruction_natures: BTreeMap<String, OperationNature>,
    pub added_constraints: Vec<Constraint>,
    pub notes: Vec<String>,
}

/// Interfaz independiente del proveedor para análisis semántico neuronal (Nivel 3).
pub trait SemanticNeuralResolver: Send + Sync {
    /// Identificador del proveedor o backend neuronal.
    fn provider_name(&self) -> &str;
    /// Indica si el resolvedor está configurado y disponible para ejecutarse.
    fn is_available(&self) -> bool;
    /// Resuelve ambigüedades abiertas o relaciones implícitas del modelo de Nivel 1–2.
    ///
    /// # Errors
    /// Devuelve `SemanticError::NeuralResolverUnavailable` si no está configurado,
    /// o `SemanticError::NeuralResolutionFailed` si el proveedor falla.
    fn resolve(&self, model: &SemanticSkillModel) -> Result<NeuralResolutionPatch, SemanticError>;
}

/// Implementación por defecto sin llamadas de red ni coste de API (`0 USD`).
#[derive(Debug, Default, Clone, Copy)]
pub struct UnconfiguredNeuralResolver;

impl SemanticNeuralResolver for UnconfiguredNeuralResolver {
    fn provider_name(&self) -> &'static str {
        "unconfigured"
    }

    fn is_available(&self) -> bool {
        false
    }

    fn resolve(&self, _model: &SemanticSkillModel) -> Result<NeuralResolutionPatch, SemanticError> {
        Err(SemanticError::NeuralResolverUnavailable(
            "sin proveedor neuronal configurado (C5.01 opera en Nivel 1–2 con 0 USD de API)"
                .to_string(),
        ))
    }
}
