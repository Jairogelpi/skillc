//! Tipos de entrada y salida del optimizador genérico de estrategias (C2.02.03).

use std::collections::{BTreeMap, BTreeSet};
use std::fmt;

use serde::{Deserialize, Serialize};

use crate::registry::{
    Effect, EffectEnforcement, ExecutorId, RegistryError, ReliabilityEvidence, SampleEstimate,
    UnitId,
};
use crate::reuse::{DependencyCompleteness, ValidityContract};

/// Especificación de una cascada de dos etapas (`primary` → guarda → `fallback`) para una unidad.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct CascadeSpec {
    /// Identificador único de esta cascada candidata.
    pub id: String,
    /// Unidad de ejecución a la que aplica.
    pub unit_id: UnitId,
    /// Ejecutor rápido/barato de primera etapa.
    pub primary: ExecutorId,
    /// Ejecutor de respaldo al que se escala cuando la guarda lo decide.
    pub fallback: ExecutorId,
    /// Coste único de construcción/calibración de la guarda (USD).
    pub guard_build_usd: f64,
    /// Coste recurrente de evaluar la guarda por ejecución (USD).
    pub guard_exec_usd: f64,
    /// Latencia p95 de la guarda en milisegundos.
    pub guard_latency_p95_ms: u64,
    /// Efectos potenciales propios de la guarda o verificador de escalado.
    pub guard_effects: BTreeSet<Effect>,
    /// Nivel de cumplimiento garantizado para los efectos de la guarda.
    pub guard_enforcement: EffectEnforcement,
    /// Tasa de escalado observada (casos escalados / total de casos evaluados).
    pub escalations: SampleEstimate,
    /// Calidad observada en los casos resueltos directamente por `primary` (sin escalar).
    pub direct_quality: SampleEstimate,
    /// Cobertura observada en los casos resueltos directamente por `primary`.
    pub direct_coverage: SampleEstimate,
    /// Calidad del respaldo condicionada a los casos efectivamente escalados: `P(correcto | escalado)`.
    pub fallback_quality_on_escalated: SampleEstimate,
    /// Cobertura del respaldo condicionada a los casos efectivamente escalados: `P(cubierto | escalado)`.
    pub fallback_coverage_on_escalated: SampleEstimate,
}

/// Modelo completo de costes de la reutilización exacta (`X0`, C3.01.2).
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct ReuseCostModel {
    /// Coste único de configurar el contrato de validez y el índice inverso (USD).
    pub build_usd: f64,
    /// Coste recurrente de calcular la clave canónica y consultar el almacén (USD/petición).
    pub retrieve_usd: f64,
    /// Coste recurrente de comprobar huellas externas, permisos y vigencia (USD/petición).
    pub validate_usd: f64,
    /// Coste de serializar, persistir e indexar tras un fallo de caché (USD/miss).
    pub write_usd: f64,
    /// Coste opcional de verificación ligera tras un acierto (USD/hit).
    pub hit_verify_usd: f64,
    /// Coste amortizado de almacenamiento del almacén e índice inverso (USD/petición).
    pub storage_usd_per_run: f64,
    /// Coste amortizado de mantenimiento, compactación e invalidación (USD/petición).
    pub maintenance_usd_per_run: f64,
}

impl ReuseCostModel {
    /// Valida que todos los costes sean finitos y no negativos.
    ///
    /// # Errors
    /// Devuelve [`OptimizerError::InvalidProblem`] si algún coste es negativo o no finito.
    pub fn validate(&self, context: &str) -> Result<(), OptimizerError> {
        for (name, val) in [
            ("build_usd", self.build_usd),
            ("retrieve_usd", self.retrieve_usd),
            ("validate_usd", self.validate_usd),
            ("write_usd", self.write_usd),
            ("hit_verify_usd", self.hit_verify_usd),
            ("storage_usd_per_run", self.storage_usd_per_run),
            ("maintenance_usd_per_run", self.maintenance_usd_per_run),
        ] {
            if !val.is_finite() || val < 0.0 {
                return Err(OptimizerError::InvalidProblem(format!(
                    "{context}.{name} debe ser finito y >= 0.0, recibido {val}"
                )));
            }
        }
        Ok(())
    }
}

/// Especificación de reutilización exacta (`X0 -> backing_executor`) para una unidad (C3.01.2).
///
/// Modela explícitamente la calidad condicionada a aciertos y fallos (`Q = h*Q_hit + (1-h)*Q_miss`),
/// el riesgo de obsolescencia si la validación no es `Enforced` y la dependencia temporal de `hit_rate`.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ReuseSpec {
    /// Identificador único de esta política de reutilización candidata.
    pub id: String,
    /// Unidad de ejecución a la que aplica.
    pub unit_id: UnitId,
    /// Ejecutor de respaldo utilizado cuando la caché falla o invalida (`miss`).
    pub backing_executor: ExecutorId,
    /// Contrato de validez exacta exigible a la entrada almacenada.
    pub validity: ValidityContract,
    /// Tasa de acierto efectivo observada sobre una secuencia de desarrollo (aprox. Wilson).
    pub hit_rate: SampleEstimate,
    /// Calidad condicionada a los casos resueltos por acierto de caché (`P(correcto | hit)`).
    pub hit_quality: ReliabilityEvidence,
    /// Cobertura condicionada a los casos resueltos por acierto de caché (`P(cubierto | hit)`).
    pub hit_coverage: ReliabilityEvidence,
    /// Calidad condicionada a los casos de fallo de caché (`P(correcto | miss)`).
    pub miss_quality: ReliabilityEvidence,
    /// Cobertura condicionada a los casos de fallo de caché (`P(cubierto | miss)`).
    pub miss_coverage: ReliabilityEvidence,
    /// Riesgo residual de acierto obsoleto (solo relevante si `validity.enforcement < Enforced`).
    pub stale_risk: ReliabilityEvidence,
    /// Desglose completo de costes de consulta, validación, escritura, almacenamiento y mantenimiento.
    pub reuse_cost: ReuseCostModel,
    /// Latencia p95 en caso de acierto validado (ms).
    pub hit_latency_p95_ms: u64,
}

/// Estrategia elegida para una unidad individual.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum UnitStrategy {
    /// Un único ejecutor candidato.
    Single {
        /// Identificador del ejecutor elegido.
        executor_id: ExecutorId,
    },
    /// Cascada de dos etapas con guarda.
    Cascade {
        /// Identificador de la cascada elegida.
        cascade_id: String,
        /// Ejecutor primario.
        primary: ExecutorId,
        /// Ejecutor de respaldo.
        fallback: ExecutorId,
    },
    /// Reutilización exacta (`X0`) respaldada por un ejecutor en caso de fallo o invalidación.
    Cached {
        /// Identificador de la política de reutilización elegida.
        cache_id: String,
        /// Ejecutor de respaldo en caso de *miss*.
        backing: ExecutorId,
    },
}

impl UnitStrategy {
    /// Etiqueta estable y legible para desempates e informes.
    #[must_use]
    pub fn label(&self) -> String {
        match self {
            Self::Single { executor_id } => format!("single:{}", executor_id.as_str()),
            Self::Cascade {
                cascade_id,
                primary,
                fallback,
            } => format!(
                "cascade:{cascade_id}({}->{})",
                primary.as_str(),
                fallback.as_str()
            ),
            Self::Cached { cache_id, backing } => {
                format!("cached:{cache_id}(X0->{})", backing.as_str())
            }
        }
    }
}

/// Coste adicional de interacción/reparación entre un ejecutor aguas arriba y otro aguas abajo.
///
/// Modela el coste adicional por ejecución cuando la elección en `upstream_unit` afecta al trabajo
/// necesario en `downstream_unit` (corrección 3.3 de C2.00).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct InteractionPenalty {
    /// Unidad productora (aguas arriba).
    pub upstream_unit: UnitId,
    /// Ejecutor concreto (o primario/respaldo) en la unidad aguas arriba.
    pub upstream_executor: ExecutorId,
    /// Unidad consumidora (aguas abajo).
    pub downstream_unit: UnitId,
    /// Ejecutor concreto en la unidad aguas abajo.
    pub downstream_executor: ExecutorId,
    /// Coste recurrente adicional por ejecución (USD, `>= 0.0`).
    pub extra_exec_usd: f64,
    /// Explicación de por qué existe esta penalización.
    pub reason: String,
}

/// Problema de optimización de estrategias sobre un subconjunto (o totalidad) del registro.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct OptimizationProblem {
    /// Unidades que componen la habilidad a optimizar.
    pub units: Vec<UnitId>,
    /// Horizonte de ejecuciones previstas (`>= 1`) para amortizar el coste de construcción.
    pub horizon: u64,
    /// Calidad conservadora mínima global (`[0.0, 1.0]`, cota de la unión).
    pub min_quality: f64,
    /// Cobertura conservadora mínima global (`[0.0, 1.0]`, cota de la unión).
    pub min_coverage: f64,
    /// Presupuesto máximo opcional de latencia p95 acumulada estimada (ms).
    ///
    /// Nota: es una aproximación presupuestaria (suma de p95 por unidad), no una garantía estadística
    /// del percentil 95 de extremo a extremo.
    pub max_latency_p95_ms: Option<u64>,
    /// Cuantil `z >= 0` para intervalos de Wilson (`1.96` por defecto).
    pub confidence_z: f64,
    /// Dominio de validez exigido a los perfiles; si es `Some`, rechaza perfiles de otro dominio.
    pub required_validity_domain: Option<String>,
    /// Cascadas candidatas a evaluar junto a los ejecutores individuales.
    pub cascades: Vec<CascadeSpec>,
    /// Políticas candidatas de reutilización exacta (`X0 -> backing`, C3.01.2).
    #[serde(default)]
    pub reuse_specs: Vec<ReuseSpec>,
    /// Penalizaciones de interacción entre pares de ejecutores dependientes.
    pub interactions: Vec<InteractionPenalty>,
}

/// Motivo estructurado por el que un candidato fue descartado.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "reason", rename_all = "snake_case")]
pub enum RejectionReason {
    /// El perfil pertenece a un dominio de validez distinto al exigido por el problema.
    ValidityDomainMismatch {
        /// Dominio declarado en el perfil.
        found: String,
        /// Dominio exigido por el problema.
        required: String,
    },
    /// El candidato declara efectos no permitidos por el contrato de la unidad.
    ForbiddenEffects {
        /// Efectos prohibidos detectados.
        effects: Vec<Effect>,
    },
    /// El nivel de cumplimiento de efectos es inferior al exigido por el contrato.
    InsufficientEnforcement {
        /// Nivel que ofrece el candidato.
        found: EffectEnforcement,
        /// Nivel exigido por el contrato.
        required: EffectEnforcement,
    },
    /// Sin muestras de calidad (`trials == 0`).
    ZeroQualitySamples,
    /// Sin muestras de cobertura (`trials == 0`).
    ZeroCoverageSamples,
    /// La cota conservadora de calidad está por debajo de la cota local o global.
    QualityBelowMinimum {
        /// Cota inferior de Wilson calculada.
        lower_bound: f64,
        /// Mínimo requerido.
        required: f64,
    },
    /// La cota conservadora de cobertura está por debajo de la cota local o global.
    CoverageBelowMinimum {
        /// Cota inferior de Wilson calculada.
        lower_bound: f64,
        /// Mínimo requerido.
        required: f64,
    },
    /// La latencia p95 del candidato ya excede el presupuesto global.
    LatencyExceedsBudget {
        /// Latencia p95 del candidato (ms).
        latency_p95_ms: u64,
        /// Presupuesto máximo (ms).
        budget_ms: u64,
    },
    /// La unidad no tiene completitud de dependencias verificada para habilitar `X0`.
    IncompleteDependencyProof {
        /// Estado de completitud encontrado.
        found: DependencyCompleteness,
    },
    /// La unidad tiene efectos de mutación o indeterminados incompatibles con caché directa.
    UncacheableSideEffects {
        /// Efectos incompatibles detectados.
        effects: Vec<Effect>,
    },
    /// Una dependencia es `Unknown`, `Unobservable`, `Opaque` o falta en el contrato.
    UncacheableDependency {
        /// Dependencia o contrato afectado.
        dep_id: String,
        /// Motivo concreto.
        detail: String,
    },
    /// Un `ContextPlan` excluye dependencias sin evidencia válida o fuera de dominio.
    UnprovenContextExclusion {
        /// Identificador del plan de contexto.
        plan_id: String,
        /// Motivo concreto.
        detail: String,
    },
}

/// Registro explicable de un candidato descartado antes de la búsqueda combinatoria.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct RejectedCandidate {
    /// Unidad a la que pertenecía el candidato.
    pub unit_id: UnitId,
    /// Etiqueta del candidato descartado.
    pub candidate_label: String,
    /// Lista de motivos de rechazo.
    pub reasons: Vec<RejectionReason>,
}

/// Desglose de costes totales en USD sobre el horizonte `N`.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct CostBreakdown {
    /// Suma de costes únicos de construcción/calibración.
    pub build_usd: f64,
    /// Coste recurrente de ejecución multiplicado por `N`.
    pub exec_usd: f64,
    /// Coste recurrente de verificación multiplicado por `N`.
    pub verify_usd: f64,
    /// Coste recurrente de interacciones entre unidades dependientes multiplicado por `N`.
    pub interaction_usd: f64,
    /// Suma total (`build + exec + verify + interaction`).
    pub total_usd: f64,
}

/// Plan de ejecución óptimo seleccionado dentro del espacio de candidatos evaluado.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct SelectedPlan {
    /// Asignación óptima de estrategia por unidad.
    pub strategy: BTreeMap<UnitId, UnitStrategy>,
    /// Desglose de costes en el horizonte `N`.
    pub cost: CostBreakdown,
    /// Cota inferior conservadora global de calidad (cota de la unión).
    pub conservative_quality: f64,
    /// Cota inferior conservadora global de cobertura (cota de la unión).
    pub conservative_coverage: f64,
    /// Estimación acumulada de latencia p95 (suma de p95 por unidad; no garantiza p95 global).
    pub cumulative_latency_p95_estimate_ms: u64,
    /// Número de combinaciones completas factibles evaluadas.
    pub feasible_evaluated: u64,
    /// Número de ramas podadas por *Branch-and-Bound*.
    pub pruned_branches: u64,
}

/// Informe explícito cuando ninguna estrategia satisface las restricciones.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct AbstentionReport {
    /// Resumen legible del motivo de la abstención.
    pub summary: String,
    /// Unidades que quedaron sin ningún candidato localmente admisible.
    pub units_without_admissible_candidates: Vec<UnitId>,
}

/// Decisión del optimizador: plan seleccionado o abstención explícita.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "decision", rename_all = "snake_case")]
pub enum Decision {
    /// Se encontró una estrategia admisible óptima en el espacio evaluado.
    Selected(SelectedPlan),
    /// Ninguna estrategia cumple las restricciones; el optimizador se abstiene.
    Abstain(AbstentionReport),
}

/// Resultado completo y explicable de una ejecución del optimizador.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct OptimizationOutcome {
    /// Decisión final (`Selected` o `Abstain`).
    pub decision: Decision,
    /// Candidatos descartados localmente con sus motivos exactos.
    pub rejected_candidates: Vec<RejectedCandidate>,
    /// Notas sobre incertidumbre muestral, perfiles sintéticos y supuestos conservadores.
    pub uncertainty_notes: Vec<String>,
}

/// Error estructural en la definición del problema de optimización.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum OptimizerError {
    /// Error heredado de la validación del registro.
    Registry(RegistryError),
    /// El problema no contiene unidades o tiene un parámetro inválido.
    InvalidProblem(String),
    /// Una unidad referenciada en el problema no existe en el registro.
    UnknownUnit(UnitId),
    /// Un ejecutor referenciado en una cascada o interacción no existe en el registro.
    UnknownExecutor(ExecutorId),
    /// Falta en `problem.units` una dependencia aguas arriba de otra unidad incluida.
    MissingDependency {
        /// Unidad incluida en el problema.
        unit: UnitId,
        /// Dependencia requerida que no está en `problem.units`.
        dependency: UnitId,
    },
}

impl From<RegistryError> for OptimizerError {
    fn from(value: RegistryError) -> Self {
        Self::Registry(value)
    }
}

impl fmt::Display for OptimizerError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Registry(e) => write!(f, "error en el registro: {e}"),
            Self::InvalidProblem(msg) => write!(f, "problema inválido: {msg}"),
            Self::UnknownUnit(id) => write!(f, "unidad desconocida en el problema: {id}"),
            Self::UnknownExecutor(id) => write!(f, "ejecutor desconocido en el problema: {id}"),
            Self::MissingDependency { unit, dependency } => {
                write!(
                    f,
                    "la unidad {unit} depende de {dependency}, que no está incluida en el problema"
                )
            }
        }
    }
}

impl std::error::Error for OptimizerError {}
