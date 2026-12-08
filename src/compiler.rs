//! Compilador experimental (E1.C1.05): de habilidad + trazas a un [`SkillProgram`](crate::program::SkillProgram)
//! con código parametrizado.
//!
//! Entradas (las únicas que ve; el oráculo, los verificadores y los casos no existen en su entorno): `task.md`
//! (sin cabecera), los SKILL.md, los datos visibles y los programas recuperados de las trazas.
//!
//! Seis subfases:
//!
//! | Subfase | Módulo | Qué hace |
//! | :--- | :--- | :--- |
//! | 05.01 | [`request`] | Extrae de la petición los números que pueden variar (candidatos a parámetro) |
//! | 05.02 | [`binding`] | Vincula cada parámetro con apariciones concretas del código, con evidencia ([`facts`]: hechos del frontend de Python) |
//! | 05.03 | [`transform`] | Sustituye las apariciones vinculadas por lecturas del parámetro |
//! | 05.04 | [`plan`], [`checks`], [`property`], [`schema`] | Planifica ejecuciones y evalúa comprobaciones propias |
//! | 05.05 | [`select`], [`equivalence`] | Agrupa candidatos verificados y elige uno, o se abstiene |
//! | 05.06 | [`emit`] | Emite la IR y el código compilado |
//!
//! **Genérico frente a específico.** Todo es genérico salvo [`knowledge`], que activa una propiedad de la tarea
//! (coherencia de precios marginales) solo si encuentra en las entradas las citas que la justifican. Cada decisión
//! registra su regla y si es genérica, heurística de la tarea o manual.

pub mod binding;
pub mod checks;
pub mod emit;
pub mod equivalence;
pub mod facts;
pub mod knowledge;
pub mod plan;
pub mod property;
pub mod request;
pub mod rng;
pub mod schema;
pub mod select;
pub mod sha256;
pub mod transform;

#[cfg(test)]
mod tests;

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::program::{Package, RuleKind};
use crate::syntax::{Language, ProvenanceLevel};

/// Resultado del análisis de un candidato (05.01–05.03).
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CandidateAnalysis {
    pub unit: String,
    pub binding: binding::CandidateBinding,
    /// Sustituciones aplicadas (vacío si no es parametrizable).
    pub edits: Vec<transform::Edit>,
    /// (fichero, SHA-256 del código compilado) de los ficheros transformados.
    pub compiled: Vec<(String, String)>,
}

/// Todo lo que la fase `analyze` deja para `select`: la fase `select` no vuelve a leer el código.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Analysis {
    pub config: Config,
    /// Ficheros de datos visibles (entradas del contrato).
    pub data_files: Vec<String>,
    /// Ficheros de salida que pide la petición.
    pub outputs: Vec<String>,
    pub request: request::Request,
    pub template: String,
    pub example: Option<Value>,
    pub knowledge: knowledge::Knowledge,
    pub properties: Vec<property::SubgradientProperty>,
    pub log: Vec<Logged>,
    pub candidates: Vec<CandidateAnalysis>,
    pub seconds: f64,
}

/// Configuración de una compilación (`config.json` de la entrada).
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Config {
    /// Variante (p. ej. `"C1"`, `"C1-S"`): solo se registra.
    pub variant: String,
    pub skill_id: String,
    pub seed: u64,
    /// Límite de tiempo de cada ejecución de un candidato.
    pub run_timeout_s: u64,
    pub workdir: String,
    pub base_image: String,
    pub interpreter_version: String,
    pub packages: Vec<Package>,
}

/// Un fichero de un programa candidato.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CandidateFile {
    pub file: String,
    /// `entry`, `module`, `produces X` o `postprocess` (de la recuperación, E1.C1.02).
    pub role: String,
    pub provenance: ProvenanceLevel,
    pub sha256: String,
}

/// Un programa recuperado de una traza (`candidates.json` de la entrada).
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Candidate {
    pub unit: String,
    pub files: Vec<CandidateFile>,
}

impl Candidate {
    /// Ficheros que se ejecutan, en orden: productores, entrada, postproceso. Los módulos solo se importan.
    #[must_use]
    pub fn steps(&self) -> Vec<&CandidateFile> {
        let rank = |role: &str| match role.split_whitespace().next() {
            Some("produces") => Some(0),
            Some("entry") => Some(1),
            Some("postprocess") => Some(2),
            _ => None,
        };
        let mut steps: Vec<_> = self
            .files
            .iter()
            .filter(|f| rank(&f.role).is_some())
            .collect();
        steps.sort_by_key(|f| rank(&f.role));
        steps
    }
}

/// Una decisión del compilador con su regla (instrucción 9: registrar reglas e intervenciones).
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Logged {
    pub rule: String,
    pub kind: RuleKind,
    pub detail: String,
}

impl Logged {
    #[must_use]
    pub fn new(rule: &str, kind: RuleKind, detail: impl Into<String>) -> Self {
        Self {
            rule: rule.to_owned(),
            kind,
            detail: detail.into(),
        }
    }
}

/// Lenguaje de los artefactos que este compilador sabe transformar.
pub const TARGET_LANGUAGE: Language = Language::Python;
