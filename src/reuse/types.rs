//! Tipos de dependencias de información y planes de contexto (C3.01.2).

use std::collections::{BTreeMap, BTreeSet};

use serde::{Deserialize, Serialize};

use crate::registry::{ExecutionUnit, RegistryError, UnitId};

/// Estado de completitud del conjunto de dependencias de información de una unidad.
///
/// Corrección C3.00 §3.1: una lista vacía de dependencias (incluida la compatibilidad con C1/C2)
/// nunca se interpreta como ausencia de dependencias; por defecto es [`Self::Unknown`].
#[derive(
    Debug, Clone, Copy, Default, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize,
)]
#[serde(rename_all = "snake_case")]
pub enum DependencyCompleteness {
    /// No está demostrado que el conjunto de dependencias sea completo (prohíbe `X0`).
    #[default]
    Unknown,
    /// Completitud estimada empíricamente sobre muestras, sin garantía estructural (prohíbe `X0` estricto).
    EmpiricallyEstimated,
    /// Completitud justificada por contrato o análisis estructural verificado (permite `X0`).
    VerifiedComplete,
}

/// Naturaleza de la fuente de información de la que depende una unidad.
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum DependencyKind {
    /// Entrada primaria de la petición o documento principal.
    PrimaryInput,
    /// Salida producida por una unidad aguas arriba.
    UpstreamOutput {
        /// Identificador de la unidad productora.
        unit_id: UnitId,
    },
    /// Versión de código, prompt, esquema o `SKILL.md`.
    ArtifactVersion,
    /// Estado externo observable (fichero, tabla, índice).
    ExternalState,
    /// Parámetro o política de configuración.
    ConfigParam,
    /// Política de permisos o ámbito de acceso.
    PermissionPolicy,
}

/// Granularidad y semántica de la dependencia, incluyendo búsquedas negativas y conjuntos.
///
/// Corrección C3.00 §3.2: permite invalidar entradas cacheadas cuando un registro inexistente
/// pasa a existir o cuando cambia el conjunto de registros que satisfacen un predicado.
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(tag = "scope", rename_all = "snake_case")]
pub enum DependencyTarget {
    /// Campo concreto dentro de un registro.
    ExactField {
        /// Nombre lógico de la fuente.
        source: String,
        /// Clave del registro.
        key: String,
        /// Campo específico.
        field: String,
    },
    /// Registro individual identificado por clave.
    RecordKey {
        /// Nombre lógico de la fuente.
        source: String,
        /// Clave del registro.
        key: String,
    },
    /// Búsqueda negativa: el resultado depende de que `key` NO exista en `source`.
    NegativeLookup {
        /// Nombre lógico de la fuente.
        source: String,
        /// Clave consultada cuya ausencia determinó el resultado.
        key: String,
    },
    /// Conjunto de registros definido por un predicado lógico (p. ej. `active=true`).
    ExistenceSet {
        /// Nombre lógico de la fuente.
        source: String,
        /// Expresión o nombre canónico del predicado.
        predicate: String,
    },
    /// Fragmento o página concreta de un documento.
    DocumentSlice {
        /// Identificador del documento.
        source: String,
        /// Identificador del fragmento o página.
        slice_id: String,
    },
    /// Fuente completa (cualquier cambio en la fuente invalida todas las entradas asociadas).
    WholeSource {
        /// Nombre lógico de la fuente.
        source: String,
    },
    /// Dependencia opaca no descomponible (tratada conservadoramente como no cacheable).
    Opaque,
}

/// Capacidad de observar cambios de estado en una dependencia.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Observability {
    /// Puede resumirse mediante huella criptográfica (SHA-256).
    Digestable,
    /// Dispone de versión externa verificable (revisión, `ETag`, commit).
    Versioned,
    /// No es observable de forma fiable (prohíbe caché exacta).
    Unobservable,
}

/// Clasificación informacional de una dependencia dentro del Context Compiler.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ContextClass {
    /// Obligatoria: omitirla altera la semántica o incumple el contrato.
    Mandatory,
    /// Opcional: puede omitirse en planes ligeros sujeto a perfilado.
    Optional,
    /// Derivable determinísticamente (`X1`) desde fuentes `Mandatory`.
    Derivable,
    /// Redundante: irrelevante para el resultado dentro del dominio de validez.
    Redundant,
    /// Desconocida: tratamiento conservador (no se descarta ni se cachea).
    Unknown,
}

/// Origen de la clasificación de una dependencia.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DependencyEvidence {
    /// Declarada explícitamente en el contrato o esquema.
    Declared,
    /// Inferida mediante análisis estático verificable.
    StaticAnalyzed,
    /// Observada empíricamente en desarrollo.
    ObservedEmpirical,
    /// Suposición sin respaldo (no autoriza optimizaciones inseguras).
    Assumed,
}

/// Evidencia que respalda la exclusión de dependencias `Redundant` en un [`ContextPlan`].
///
/// Corrección C3.00 §3.5: separa la redundancia demostrada estructuralmente de la estimada
/// empíricamente (vinculada a un dominio de validez y perfil).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum RedundancyEvidence {
    /// Demostrada estructuralmente (p. ej. el esquema o análisis estático prueba que no se lee).
    StructurallyProven {
        /// Justificación verificable de la independencia estructural.
        justification: String,
    },
    /// Estimada empíricamente dentro de un dominio de validez concreto.
    EmpiricallyEstimated {
        /// Dominio de validez en el que se midió la no degradación.
        validity_domain: String,
        /// Identificador o referencia del perfil de calidad asociado.
        quality_profile: String,
    },
    /// Supuesta sin evidencia (rechazada por el optimizador para exclusión).
    Assumed,
}

/// Dependencia de información tipada de una unidad de ejecución.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct InformationDependency {
    /// Identificador lógico estable de la dependencia.
    pub dep_id: String,
    /// Tipo de fuente.
    pub kind: DependencyKind,
    /// Granularidad y semántica (incluyendo búsquedas negativas y conjuntos).
    pub target: DependencyTarget,
    /// Observabilidad de cambios.
    pub observability: Observability,
    /// Clase informacional para el Context Compiler.
    pub class: ContextClass,
    /// Origen de la clasificación.
    pub evidence: DependencyEvidence,
}

impl InformationDependency {
    /// Valida que el identificador de la dependencia no esté vacío.
    ///
    /// # Errors
    /// Devuelve [`RegistryError::InvalidValue`] si `dep_id` está vacío.
    pub fn validate(&self, context: &str) -> Result<(), RegistryError> {
        if self.dep_id.trim().is_empty() {
            return Err(RegistryError::InvalidValue {
                context: format!("{context}.dep_id"),
                reason: "dep_id no puede estar vacío".to_string(),
            });
        }
        Ok(())
    }
}

/// Plan de compilación de contexto asociado a un ejecutor candidato.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ContextPlan {
    /// Identificador único del plan de contexto.
    pub id: String,
    /// Versión del selector/compilador de contexto.
    pub version: String,
    /// Dependencias `Mandatory` y `Optional` incluidas.
    pub included_deps: Vec<String>,
    /// Dependencias `Derivable` sustituidas por hechos deterministas `X1`.
    pub derived_deps: Vec<String>,
    /// Fuentes base de las que deriva cada dependencia en `derived_deps` (`dep_id -> [fuentes]`).
    #[serde(default)]
    pub derivation_sources: BTreeMap<String, Vec<String>>,
    /// Dependencias `Redundant` excluidas del contexto.
    pub excluded_deps: Vec<String>,
    /// Evidencia que respalda las exclusiones declaradas.
    pub redundancy_evidence: RedundancyEvidence,
    /// Coste recurrente por ejecución de seleccionar/filtrar el contexto (USD).
    pub select_cost_usd: f64,
    /// Latencia p95 recurrente de seleccionar/filtrar el contexto (ms).
    pub select_latency_p95_ms: u64,
}

impl ContextPlan {
    /// Valida los campos numéricos e identificadores del plan de contexto.
    ///
    /// # Errors
    /// Devuelve [`RegistryError::InvalidValue`] si algún campo es inválido.
    pub fn validate(&self, context: &str) -> Result<(), RegistryError> {
        if self.id.trim().is_empty() {
            return Err(RegistryError::InvalidValue {
                context: format!("{context}.id"),
                reason: "id de ContextPlan no puede estar vacío".to_string(),
            });
        }
        if self.version.trim().is_empty() {
            return Err(RegistryError::InvalidValue {
                context: format!("{context}.version"),
                reason: "version de ContextPlan no puede estar vacía".to_string(),
            });
        }
        if !self.select_cost_usd.is_finite() || self.select_cost_usd < 0.0 {
            return Err(RegistryError::InvalidValue {
                context: format!("{context}.select_cost_usd"),
                reason: format!(
                    "debe ser finito y >= 0.0, recibido {}",
                    self.select_cost_usd
                ),
            });
        }
        if let RedundancyEvidence::StructurallyProven { justification } = &self.redundancy_evidence
        {
            if justification.trim().is_empty() {
                return Err(RegistryError::InvalidValue {
                    context: format!("{context}.redundancy_evidence.justification"),
                    reason: "la justificación estructural no puede estar vacía".to_string(),
                });
            }
        }
        Ok(())
    }

    /// Comprueba respecto a una [`ExecutionUnit`] que todas las dependencias `Mandatory` y
    /// `Unknown` se conservan en `included_deps` y que cada `derived_dep` está vinculada a sus fuentes.
    ///
    /// # Errors
    /// Devuelve una descripción del primer incumplimiento estructural detectado.
    pub fn validate_against_unit(&self, unit: &ExecutionUnit) -> Result<(), String> {
        let included: BTreeSet<&str> = self.included_deps.iter().map(String::as_str).collect();
        let excluded: BTreeSet<&str> = self.excluded_deps.iter().map(String::as_str).collect();
        let unit_dep_ids: BTreeSet<&str> = unit
            .info_dependencies
            .iter()
            .map(|d| d.dep_id.as_str())
            .collect();

        for dep in &unit.info_dependencies {
            match dep.class {
                ContextClass::Mandatory | ContextClass::Unknown => {
                    if excluded.contains(dep.dep_id.as_str()) {
                        return Err(format!(
                            "el plan '{}' excluye la dependencia {:?} '{}'",
                            self.id, dep.class, dep.dep_id
                        ));
                    }
                    if !included.contains(dep.dep_id.as_str()) {
                        return Err(format!(
                            "el plan '{}' omite la dependencia {:?} '{}'",
                            self.id, dep.class, dep.dep_id
                        ));
                    }
                }
                ContextClass::Optional | ContextClass::Derivable | ContextClass::Redundant => {}
            }
        }

        for d_id in &self.derived_deps {
            let Some(sources) = self.derivation_sources.get(d_id) else {
                return Err(format!(
                    "la dependencia derivable '{d_id}' en '{}' no declara sus fuentes en derivation_sources",
                    self.id
                ));
            };
            if sources.is_empty() {
                return Err(format!(
                    "la dependencia derivable '{d_id}' en '{}' tiene lista vacía de fuentes",
                    self.id
                ));
            }
            for src in sources {
                if !unit_dep_ids.contains(src.as_str()) {
                    return Err(format!(
                        "la fuente '{src}' de '{d_id}' en '{}' no existe en la unidad",
                        self.id
                    ));
                }
            }
        }
        Ok(())
    }
}
