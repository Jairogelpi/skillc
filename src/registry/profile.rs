//! Perfiles de ejecutores, estimaciones muestrales conservadoras (Wilson) y modelos de coste.

use std::collections::BTreeSet;

use serde::{Deserialize, Serialize};

use super::error::RegistryError;
use super::types::{Effect, EffectEnforcement, ExecutorClass, ExecutorId, ProfileOrigin, UnitId};
use crate::reuse::ContextPlan;

/// Estimación muestral binomial (`successes` éxitos en `trials` pruebas).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub struct SampleEstimate {
    /// Número de éxitos observados.
    pub successes: u64,
    /// Número total de pruebas observadas.
    pub trials: u64,
}

impl SampleEstimate {
    /// Crea una estimación muestral validada (`successes <= trials`).
    ///
    /// # Errors
    /// Devuelve [`RegistryError::InvalidValue`] si `successes > trials`.
    pub fn new(successes: u64, trials: u64) -> Result<Self, RegistryError> {
        let est = Self { successes, trials };
        est.validate("SampleEstimate")?;
        Ok(est)
    }

    /// Valida que `successes <= trials`.
    ///
    /// # Errors
    /// Devuelve [`RegistryError::InvalidValue`] si `successes > trials`.
    pub fn validate(self, context: &str) -> Result<(), RegistryError> {
        if self.successes > self.trials {
            return Err(RegistryError::InvalidValue {
                context: context.to_string(),
                reason: format!(
                    "successes ({}) no puede superar trials ({})",
                    self.successes, self.trials
                ),
            });
        }
        Ok(())
    }

    /// Media muestral bruta `successes / trials`, o `None` si `trials == 0`.
    #[must_use]
    #[allow(clippy::cast_precision_loss)]
    pub fn point_estimate(self) -> Option<f64> {
        if self.trials == 0 {
            None
        } else {
            Some(self.successes as f64 / self.trials as f64)
        }
    }

    /// Cota inferior del intervalo de Wilson para un cuantil `z >= 0`.
    ///
    /// Si `trials == 0`, devuelve `0.0` (análisis conservador: sin evidencia no se asume calidad).
    #[must_use]
    #[allow(clippy::cast_precision_loss)]
    pub fn wilson_lower(self, z: f64) -> f64 {
        if self.trials == 0 {
            return 0.0;
        }
        let n = self.trials as f64;
        let p = self.successes as f64 / n;
        let z2 = z * z;
        let denom = 1.0 + z2 / n;
        let center = p + z2 / (2.0 * n);
        let margin = z * ((p * (1.0 - p) + z2 / (4.0 * n)) / n).sqrt();
        ((center - margin) / denom).clamp(0.0, 1.0)
    }

    /// Cota superior del intervalo de Wilson para un cuantil `z >= 0`.
    ///
    /// Si `trials == 0`, devuelve `1.0` (análisis conservador para tasas de escalado o error).
    #[must_use]
    #[allow(clippy::cast_precision_loss)]
    pub fn wilson_upper(self, z: f64) -> f64 {
        if self.trials == 0 {
            return 1.0;
        }
        let n = self.trials as f64;
        let p = self.successes as f64 / n;
        let z2 = z * z;
        let denom = 1.0 + z2 / n;
        let center = p + z2 / (2.0 * n);
        let margin = z * ((p * (1.0 - p) + z2 / (4.0 * n)) / n).sqrt();
        ((center + margin) / denom).clamp(0.0, 1.0)
    }
}

/// Modelo de costes de un ejecutor en USD.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct CostModel {
    /// Coste único de construcción, compilación o calibración (amortizable).
    pub build_usd: f64,
    /// Coste esperado por ejecución individual.
    pub exec_usd: f64,
    /// Coste esperado de verificación por ejecución individual.
    pub verify_usd: f64,
}

impl CostModel {
    /// Valida que todos los costes sean finitos y no negativos.
    ///
    /// # Errors
    /// Devuelve [`RegistryError::InvalidValue`] si algún coste es negativo o no finito.
    pub fn validate(&self, context: &str) -> Result<(), RegistryError> {
        for (name, val) in [
            ("build_usd", self.build_usd),
            ("exec_usd", self.exec_usd),
            ("verify_usd", self.verify_usd),
        ] {
            if !val.is_finite() || val < 0.0 {
                return Err(RegistryError::InvalidValue {
                    context: format!("{context}.{name}"),
                    reason: format!("debe ser finito y >= 0.0, recibido {val}"),
                });
            }
        }
        Ok(())
    }

    /// Coste total esperado sobre un horizonte de `horizon` ejecuciones.
    #[must_use]
    #[allow(clippy::cast_precision_loss)]
    pub fn total_for_horizon(&self, horizon: u64) -> f64 {
        self.build_usd + (horizon as f64) * (self.exec_usd + self.verify_usd)
    }
}

/// Evidencia de calidad o cobertura: garantía determinista demostrable o estimación muestral empírica.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum ReliabilityEvidence {
    /// Garantía determinista demostrable (p. ej., verificador formal o contrato comprobado en runtime).
    Deterministic {
        /// Cota mínima garantizada en `[0.0, 1.0]`.
        guaranteed_min: f64,
        /// Justificación verificable de la garantía.
        justification: String,
    },
    /// Estimación empírica sobre una muestra finita (sujeta a cota conservadora de Wilson).
    Empirical(SampleEstimate),
    /// Evidencia conjunta del pipeline: la fiabilidad de esta unidad intermedia no tiene
    /// garantía determinista propia, sino que está absorbida en la medición empírica
    /// end-to-end de la unidad terminal `absorbed_by` (evitando duplicar la cota de la unión).
    PipelineJoint {
        /// Unidad terminal del DAG cuya medición empírica absorbe esta unidad.
        absorbed_by: UnitId,
        /// Nota auditable que explica la medición conjunta end-to-end.
        note: String,
    },
}

impl ReliabilityEvidence {
    /// Valida la evidencia de fiabilidad.
    ///
    /// # Errors
    /// Devuelve [`RegistryError::InvalidValue`] si los valores están fuera de rango.
    pub fn validate(&self, context: &str) -> Result<(), RegistryError> {
        match self {
            Self::Deterministic {
                guaranteed_min,
                justification,
            } => {
                if !guaranteed_min.is_finite() || !(0.0..=1.0).contains(guaranteed_min) {
                    return Err(RegistryError::InvalidValue {
                        context: format!("{context}.guaranteed_min"),
                        reason: format!("debe estar en [0.0, 1.0], recibido {guaranteed_min}"),
                    });
                }
                if justification.trim().is_empty() {
                    return Err(RegistryError::InvalidValue {
                        context: format!("{context}.justification"),
                        reason: "la garantía determinista exige una justificación no vacía"
                            .to_string(),
                    });
                }
                Ok(())
            }
            Self::Empirical(est) => est.validate(context),
            Self::PipelineJoint { note, .. } => {
                if note.trim().is_empty() {
                    return Err(RegistryError::InvalidValue {
                        context: format!("{context}.note"),
                        reason: "la evidencia conjunta de pipeline exige una nota no vacía"
                            .to_string(),
                    });
                }
                Ok(())
            }
        }
    }

    /// Cota conservadora inferior: exacta para garantías deterministas, Wilson para muestras
    /// empíricas y `1.0` marginal (error adicional `0.0`) para `PipelineJoint`, pues su error
    /// end-to-end ya está contabilizado en `absorbed_by`.
    #[must_use]
    pub fn conservative_lower(&self, z: f64) -> f64 {
        match self {
            Self::Deterministic { guaranteed_min, .. } => *guaranteed_min,
            Self::Empirical(est) => est.wilson_lower(z),
            Self::PipelineJoint { .. } => 1.0,
        }
    }

    /// Indica si falta evidencia muestral (`Empirical` con `trials == 0`).
    #[must_use]
    pub const fn is_unmeasured(&self) -> bool {
        matches!(self, Self::Empirical(est) if est.trials == 0)
    }

    /// Devuelve `true` si es una estimación empírica (sujeta a incertidumbre estadística).
    #[must_use]
    pub const fn is_empirical(&self) -> bool {
        matches!(self, Self::Empirical(_))
    }
}

/// Perfil completo de rendimiento, costes, procedencia y efectos de un ejecutor.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ExecutorProfile {
    /// Distingue perfiles sintéticos de perfiles medidos empíricamente.
    pub origin: ProfileOrigin,
    /// Procedencia de la evidencia (experimento, dataset o referencia).
    pub provenance: String,
    /// Versión del ejecutor o artefacto perfilado.
    pub version: String,
    /// Dominio de validez declarado para este perfil.
    pub validity_domain: String,
    /// Evidencia de calidad (determinista demostrable o muestral empírica).
    pub quality: ReliabilityEvidence,
    /// Evidencia de cobertura (determinista demostrable o muestral empírica).
    pub coverage: ReliabilityEvidence,
    /// Modelo de costes (construcción, ejecución, verificación).
    pub cost: CostModel,
    /// Latencia mediana en milisegundos.
    pub latency_p50_ms: u64,
    /// Latencia percentil 95 en milisegundos.
    pub latency_p95_ms: u64,
    /// Conjunto de efectos potenciales del ejecutor.
    pub effects_potential: BTreeSet<Effect>,
    /// Nivel de cumplimiento garantizado para sus efectos.
    pub effect_enforcement: EffectEnforcement,
}

impl ExecutorProfile {
    /// Valida la coherencia interna del perfil.
    ///
    /// # Errors
    /// Devuelve [`RegistryError::InvalidValue`] si las estimaciones, costes o latencias son inválidos.
    pub fn validate(&self, context: &str) -> Result<(), RegistryError> {
        self.quality.validate(&format!("{context}.quality"))?;
        self.coverage.validate(&format!("{context}.coverage"))?;
        self.cost.validate(&format!("{context}.cost"))?;
        if self.latency_p50_ms > self.latency_p95_ms {
            return Err(RegistryError::InvalidValue {
                context: format!("{context}.latency"),
                reason: format!(
                    "p50 ({}) no puede superar p95 ({})",
                    self.latency_p50_ms, self.latency_p95_ms
                ),
            });
        }
        Ok(())
    }
}

/// Implementación candidata capaz de ejecutar una unidad concreta.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Executor {
    /// Identificador único del ejecutor.
    pub id: ExecutorId,
    /// Unidad de ejecución a la que sirve.
    pub unit_id: UnitId,
    /// Clase taxonómica (`X0`–`X5`).
    pub class: ExecutorClass,
    /// Descripción breve del ejecutor.
    pub description: String,
    /// Etiquetas de contrato/formato que produce este ejecutor.
    pub output_tags: BTreeSet<String>,
    /// Etiquetas que exige a los ejecutores elegidos en las unidades de las que depende.
    pub required_upstream_tags: BTreeSet<String>,
    /// Perfil medido o sintético del ejecutor.
    pub profile: ExecutorProfile,
    /// Plan opcional de compilación/selección de contexto para este ejecutor (C3.01.2).
    #[serde(default)]
    pub context_plan: Option<ContextPlan>,
}
