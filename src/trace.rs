use serde::{Deserialize, Serialize};

use crate::value::Fields;

/// Quién ejecutó una operación de la traza (ejecutor **observado**).
///
/// Es una de tres dimensiones independientes de cada operación:
/// ejecutor (`OperationKind`), efecto (`EffectKind`) y determinismo.
/// No se debe deducir automáticamente una a partir de otra.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum OperationKind {
    /// Llamada a un modelo de lenguaje: interpretar, decidir, redactar.
    Llm,
    /// Llamada a una herramienta o API externa: consultar ingresos, gastos...
    Tool,
    /// Cálculo en código, ejecutado localmente.
    Compute,
}

impl OperationKind {
    /// ¿Fue un LLM quien ejecutó esta operación en la traza?
    ///
    /// Refleja nuestra **clasificación del ejecutor observado**, no una
    /// necesidad demostrada: que un LLM la ejecutara no prueba que no exista
    /// un ejecutor alternativo (API, código) igual de válido.
    #[must_use]
    pub fn requires_llm(self) -> bool {
        match self {
            Self::Llm => true,
            Self::Tool | Self::Compute => false,
        }
    }
}

/// Con qué estado externo **del dominio analizado** interactúa una operación.
///
/// Primer modelo de efectos: más adelante se añadirán la transmisión de
/// información, el consumo de recursos y las comunicaciones externas.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EffectKind {
    /// No interactúa con el estado externo del dominio.
    NoExternalEffect,
    /// Lee el estado externo.
    Read,
    /// Puede modificar el estado externo (aunque también lea).
    Write,
    /// No hay información suficiente sobre sus efectos.
    Unknown,
}

impl EffectKind {
    /// ¿Podría esta operación modificar el estado externo?
    ///
    /// Análisis **conservador**: `Unknown` devuelve `true` porque no podemos
    /// descartar una escritura. El desconocimiento nunca se trata como seguridad.
    #[must_use]
    pub fn may_modify_external_state(self) -> bool {
        match self {
            Self::NoExternalEffect | Self::Read => false,
            Self::Write | Self::Unknown => true,
        }
    }
}

/// Un paso individual de una traza de ejecución.
#[derive(Debug)]
pub struct TraceStep {
    pub id: u64,
    pub kind: OperationKind,
    pub effect: EffectKind,
    pub operation: String,
    /// Argumentos estructurados.
    pub input: Fields,
    /// Resultados estructurados.
    pub output: Fields,
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_llm_operations_require_an_llm() {
        assert!(OperationKind::Llm.requires_llm());
        assert!(!OperationKind::Tool.requires_llm());
        assert!(!OperationKind::Compute.requires_llm());
    }

    #[test]
    fn effect_classification_is_conservative() {
        assert!(!EffectKind::NoExternalEffect.may_modify_external_state());
        assert!(!EffectKind::Read.may_modify_external_state());
        assert!(EffectKind::Write.may_modify_external_state());
        assert!(EffectKind::Unknown.may_modify_external_state());
    }
}
