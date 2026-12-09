//! Tipos fundamentales del Capability Registry (independientes del dominio).

use std::collections::BTreeSet;
use std::fmt;

use serde::{Deserialize, Serialize};

use super::error::RegistryError;
use crate::reuse::{DependencyCompleteness, InformationDependency};

/// Identificador tipado de una unidad de ejecución (*newtype*).
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(transparent)]
pub struct UnitId(String);

impl UnitId {
    /// Crea un identificador de unidad no vacío.
    ///
    /// # Errors
    /// Devuelve [`RegistryError::EmptyId`] si `id` está vacío o solo contiene espacios.
    pub fn new(id: impl Into<String>) -> Result<Self, RegistryError> {
        let s = id.into();
        if s.trim().is_empty() {
            return Err(RegistryError::EmptyId("UnitId"));
        }
        Ok(Self(s))
    }

    /// Devuelve el identificador como cadena prestada.
    #[must_use]
    pub fn as_str(&self) -> &str {
        &self.0
    }
}

impl fmt::Display for UnitId {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.0)
    }
}

/// Identificador tipado de un ejecutor candidato (*newtype*).
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(transparent)]
pub struct ExecutorId(String);

impl ExecutorId {
    /// Crea un identificador de ejecutor no vacío.
    ///
    /// # Errors
    /// Devuelve [`RegistryError::EmptyId`] si `id` está vacío o solo contiene espacios.
    pub fn new(id: impl Into<String>) -> Result<Self, RegistryError> {
        let s = id.into();
        if s.trim().is_empty() {
            return Err(RegistryError::EmptyId("ExecutorId"));
        }
        Ok(Self(s))
    }

    /// Devuelve el identificador como cadena prestada.
    #[must_use]
    pub fn as_str(&self) -> &str {
        &self.0
    }
}

impl fmt::Display for ExecutorId {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.0)
    }
}

/// Ámbito al que pertenece un efecto (alineado con C2.01-R1).
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EffectScope {
    /// Efecto sobre datos de entrada o salida de la tarea.
    TaskData,
    /// Efecto auxiliar (temporales, entorno, red, relectura de salida).
    Auxiliary,
    /// Estado interno del harness.
    HarnessInternal,
    /// Efecto no determinable.
    Unknown,
}

/// Vocabulario tipado de efectos potenciales (C2.01-R1, v1.1).
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum Effect {
    /// Lectura de datos de entrada de la tarea.
    ReadTask,
    /// Escritura de la salida solicitada por el contrato.
    WriteOutput,
    /// Modificación, movimiento o borrado de datos de entrada.
    ModifyInput,
    /// Relectura de una salida ya generada.
    ReadOutput,
    /// Escritura o borrado de ficheros auxiliares/temporales.
    ModifyAux,
    /// Instalación de paquetes o modificación del entorno.
    Env,
    /// Acceso a red externa.
    Network,
    /// Actualización de estado interno del harness.
    HarnessState,
    /// Efecto indeterminado (tratado conservadoramente).
    Unknown,
}

impl Effect {
    /// Ámbito al que pertenece este efecto.
    #[must_use]
    pub const fn scope(self) -> EffectScope {
        match self {
            Self::ReadTask | Self::WriteOutput | Self::ModifyInput => EffectScope::TaskData,
            Self::ReadOutput | Self::ModifyAux | Self::Env | Self::Network => {
                EffectScope::Auxiliary
            }
            Self::HarnessState => EffectScope::HarnessInternal,
            Self::Unknown => EffectScope::Unknown,
        }
    }
}

/// Nivel de cumplimiento garantizado para las restricciones de efectos.
///
/// El orden es estricto: `Unverified < ObservedOnly < Enforced`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EffectEnforcement {
    /// Sin comprobación ni aislamiento de efectos.
    Unverified,
    /// Efectos observados en pruebas, sin mecanismo de cumplimiento en ejecución.
    ObservedOnly,
    /// Efectos impuestos por aislamiento, permisos o guardas verificadas en runtime.
    Enforced,
}

/// Clase taxonómica de un ejecutor candidato (`X0`–`X5`).
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ExecutorClass {
    /// `X0`: reutilización o caché verificable.
    X0Cache,
    /// `X1`: código determinista o herramienta existente.
    X1Code,
    /// `X2`: regla, heurística o modelo/clasificador local.
    X2LocalModel,
    /// `X3`: LLM pequeño con contexto mínimo.
    X3SmallLlm,
    /// `X4`: LLM avanzado con contexto mínimo.
    X4LargeLlm,
    /// `X5`: agente completo, humano o abstención.
    X5Agent,
}

/// Origen de los datos de un perfil de rendimiento.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ProfileOrigin {
    /// Perfil sintético (pruebas algorítmicas; no demuestra rendimiento real).
    Synthetic,
    /// Perfil medido empíricamente sobre un conjunto de desarrollo.
    Measured,
}

/// Contrato exigible a cualquier estrategia que ejecute una unidad.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ExecutionContract {
    /// Conjunto máximo de efectos potenciales permitidos.
    pub allowed_effects: BTreeSet<Effect>,
    /// Nivel mínimo de cumplimiento exigido para los efectos.
    pub required_enforcement: EffectEnforcement,
    /// Calidad mínima local opcional en `[0.0, 1.0]`.
    pub min_quality: Option<f64>,
    /// Cobertura mínima local opcional en `[0.0, 1.0]`.
    pub min_coverage: Option<f64>,
}

impl ExecutionContract {
    /// Valida los rangos numéricos del contrato.
    ///
    /// # Errors
    /// Devuelve [`RegistryError::InvalidValue`] si alguna cota está fuera de `[0.0, 1.0]` o no es finita.
    pub fn validate(&self, context: &str) -> Result<(), RegistryError> {
        if let Some(q) = self.min_quality {
            if !q.is_finite() || !(0.0..=1.0).contains(&q) {
                return Err(RegistryError::InvalidValue {
                    context: format!("{context}.min_quality"),
                    reason: format!("debe estar en [0.0, 1.0], recibido {q}"),
                });
            }
        }
        if let Some(c) = self.min_coverage {
            if !c.is_finite() || !(0.0..=1.0).contains(&c) {
                return Err(RegistryError::InvalidValue {
                    context: format!("{context}.min_coverage"),
                    reason: format!("debe estar en [0.0, 1.0], recibido {c}"),
                });
            }
        }
        Ok(())
    }
}

/// Unidad de ejecución genérica dentro de una habilidad.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ExecutionUnit {
    /// Identificador único de la unidad.
    pub id: UnitId,
    /// Descripción breve (entradas → salida).
    pub description: String,
    /// Unidades aguas arriba cuya salida consume esta unidad (DAG).
    pub depends_on: Vec<UnitId>,
    /// Contrato de efectos, cumplimiento y cotas locales.
    pub contract: ExecutionContract,
    /// Estado de completitud de las dependencias de información (C3.01.2).
    ///
    /// Por defecto es [`DependencyCompleteness::Unknown`] para mantener compatibilidad con C1/C2
    /// sin habilitar reutilización insegura.
    #[serde(default)]
    pub info_completeness: DependencyCompleteness,
    /// Dependencias de información declaradas o inferidas para esta unidad (C3.01.2).
    #[serde(default)]
    pub info_dependencies: Vec<InformationDependency>,
}
