//! Errores de validación y registro del `CapabilityRegistry`.

use std::fmt;

use super::types::{ExecutorId, UnitId};

/// Error devuelto al registrar o validar unidades y ejecutores.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum RegistryError {
    /// Identificador vacío.
    EmptyId(&'static str),
    /// Ya existe una unidad con ese identificador.
    DuplicateUnit(UnitId),
    /// Ya existe un ejecutor con ese identificador.
    DuplicateExecutor(ExecutorId),
    /// Referencia a una unidad no registrada.
    UnknownUnit(UnitId),
    /// Una unidad depende de sí misma o forma un ciclo en el DAG.
    CyclicDependency(UnitId),
    /// Parámetro numérico inválido en contrato o perfil.
    InvalidValue {
        /// Contexto del campo inválido.
        context: String,
        /// Motivo del rechazo.
        reason: String,
    },
}

impl fmt::Display for RegistryError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::EmptyId(kind) => write!(f, "identificador vacío para {kind}"),
            Self::DuplicateUnit(id) => write!(f, "unidad duplicada: {id}"),
            Self::DuplicateExecutor(id) => write!(f, "ejecutor duplicado: {id}"),
            Self::UnknownUnit(id) => write!(f, "unidad desconocida: {id}"),
            Self::CyclicDependency(id) => write!(f, "dependencia cíclica detectada en {id}"),
            Self::InvalidValue { context, reason } => {
                write!(f, "valor inválido en {context}: {reason}")
            }
        }
    }
}

impl std::error::Error for RegistryError {}
