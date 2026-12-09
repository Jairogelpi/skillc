//! Orquestador común del runtime integrado de `skillc` (C4.03).
//!
//! Conecta sin duplicar lógica los motores existentes:
//! - [`crate::manifest`] (`SkillManifest`, `RuntimePolicy`, `PlanBinding`, `SkillRequest`)
//! - [`crate::registry`] (`CapabilityRegistry`)
//! - [`crate::optimizer`] (`optimize`, filtrado por política y disponibilidad real de adaptadores)
//! - [`crate::reuse`] (`ExactCacheStore`, `RuntimeVerifierRegistry`, proyección `ContextPlan`, TOCTOU)
//! - [`crate::state`] (`StateStore`, bloqueo de ejecución por habilidad, contabilidad por intento)
//! - [`adapters`] (`UnitExecutorAdapter` `X1`–`X5`, aislamiento P0 y timeout efectivo)

pub mod adapters;

#[cfg(test)]
mod tests;

use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::Path;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Instant, SystemTime, UNIX_EPOCH};

use serde_json::Value;

use crate::compiler::sha256;
use crate::manifest::{
    AuthorizedManifestView, ExecutionMode, ExecutionStatus, IsolationCapability, ManifestError,
    ManifestExecutor, PlanBinding, PlanConstraintsDigestInput, PolicyViolation, RuntimePolicy,
    SkillManifest, SkillRequest,
};
use crate::optimizer::{
    Decision, OptimizationOutcome, OptimizationProblem, ReuseSpec, UnitStrategy, optimize,
};
use crate::registry::{
    CapabilityRegistry, Effect, EffectEnforcement, ExecutionUnit, ExecutorId, UnitId,
};
use crate::reuse::{
    ChangeEvent, ContextClass, ContractVerificationReceipt, ExactCacheStore, LookupResult,
    RuntimeVerifierRegistry, SnapshotToken, ValidityKeyInput, VerifiedInsertRequest,
    canonical_validity_key,
};
use crate::runtime::effects::Snapshot;
use crate::state::{
    CostAccounting, EffectsAuditSummary, ExecutionAttempt, ExecutionRecord, PhaseTimingsMs,
    RegisteredSkill, StateError, StateStore,
};

pub use adapters::{
    AdapterError, AgentX5Adapter, C1IsolatedRunner, DEFAULT_SUBPROCESS_TIMEOUT_MS,
    DockerC1RuntimeRunner, DockerSubprocessRunner, ExternalCommandLlmRunner,
    IsolatedSubprocessRunner, LiveLlmRunner, LlmAdapter, LocalC1ProgramRunner, MaterializedContext,
    SkillProgramAdapter, SubprocessAdapter, UnitExecutionInput, UnitExecutionOutput,
    UnitExecutorAdapter, materialized_context_sha256, strict_replay_key,
};

static RUN_ID_SEQ: AtomicU64 = AtomicU64::new(1);

fn unique_run_id(skill_id: &str, now_epoch_secs: u64) -> String {
    let ts = now_epoch_secs_fallback(now_epoch_secs);
    let seq = RUN_ID_SEQ.fetch_add(1, Ordering::Relaxed);
    format!("run-{skill_id}-{ts}-{}-{seq}", std::process::id())
}

/// Proveedor de observaciones del estado externo para comprobación TOCTOU real (C4.03 P1).
///
/// Permite que la comprobación previa a confirmar efectos (*Time of Use*) obtenga una nueva
/// observación en lugar de comparar el mismo mapa en memoria.
pub trait ExternalStateProvider: Send + Sync {
    /// Observa las huellas actuales de las dependencias solicitadas (`dep_ids`).
    fn observe(&self, dep_ids: &BTreeSet<String>) -> BTreeMap<String, String>;

    /// Observa el mapa completo disponible para construir la huella de planificación.
    fn observe_all(&self) -> BTreeMap<String, String>;
}

/// Proveedor estático sobre un mapa inmutable de huellas (útil para instantáneas inmutables).
#[derive(Debug, Clone)]
pub struct StaticStateProvider {
    state: BTreeMap<String, String>,
}

impl StaticStateProvider {
    /// Crea un proveedor estático a partir de un mapa de huellas.
    #[must_use]
    pub const fn new(state: BTreeMap<String, String>) -> Self {
        Self { state }
    }
}

impl ExternalStateProvider for StaticStateProvider {
    fn observe(&self, dep_ids: &BTreeSet<String>) -> BTreeMap<String, String> {
        if dep_ids.is_empty() {
            return BTreeMap::new();
        }
        dep_ids
            .iter()
            .filter_map(|id| self.state.get(id).map(|v| (id.clone(), v.clone())))
            .collect()
    }

    fn observe_all(&self) -> BTreeMap<String, String> {
        self.state.clone()
    }
}

/// Error de nivel de orquestación en [`SkillEngine`].
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EngineError {
    /// La habilidad solicitada no está registrada en el estado local.
    SkillNotRegistered(String),
    /// Error en el manifiesto o integridad de ficheros.
    Manifest(ManifestError),
    /// Error de persistencia o bloqueo en `.skillc/`.
    State(StateError),
    /// La política del runtime bloqueó la planificación.
    PolicyBlocked(Vec<PolicyViolation>),
    /// Error del optimizador al resolver el problema.
    Optimizer(String),
}

impl std::fmt::Display for EngineError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::SkillNotRegistered(id) => write!(f, "habilidad no registrada: '{id}'"),
            Self::Manifest(e) => write!(f, "{e}"),
            Self::State(e) => write!(f, "{e}"),
            Self::PolicyBlocked(vs) => write!(f, "bloqueado por RuntimePolicy: {vs:?}"),
            Self::Optimizer(m) => write!(f, "error del optimizador: {m}"),
        }
    }
}

impl std::error::Error for EngineError {}

/// Resultado de la fase de planificación (`plan`).
#[derive(Debug, Clone)]
pub enum PlannedExecution {
    /// Estrategia admisible seleccionada y vinculada criptográficamente mediante [`PlanBinding`].
    Selected {
        /// Vinculación exacta del plan a manifiesto, política, petición, restricciones y estado.
        binding: Box<PlanBinding>,
        /// Salida completa del optimizador (incluyendo descartes y explicación).
        outcome: OptimizationOutcome,
        /// Vista autorizada y filtrada por política y disponibilidad real de adaptadores.
        authorized_view: Box<AuthorizedManifestView>,
    },
    /// El optimizador se abstuvo explícitamente (no existe estrategia admisible o disponible).
    Abstained {
        /// Informe completo de abstención y rechazos.
        outcome: OptimizationOutcome,
    },
}

struct TopologicalRun {
    status: ExecutionStatus,
    outputs: BTreeMap<UnitId, UnitExecutionOutput>,
    attempts: Vec<ExecutionAttempt>,
    timings: PhaseTimingsMs,
    effects_audit: EffectsAuditSummary,
    notes: Vec<String>,
}

/// Resultado completo de una ejecución orquestada (`execute`).
#[derive(Debug, Clone)]
pub struct ExecutionResult {
    /// Estado final explícito (`Completed`, `Abstained`, `Rejected`, `VerificationFailed`, etc.).
    pub status: ExecutionStatus,
    /// Modo dominante de ejecución (`Real`, `Simulated`, `Replayed`, `Unconfigured`).
    pub execution_mode: ExecutionMode,
    /// Salidas producidas por cada unidad ejecutada.
    pub unit_outputs: BTreeMap<UnitId, UnitExecutionOutput>,
    /// Registro persistido en `StateStore` (incluyendo `attempts` y totales reales).
    pub record: ExecutionRecord,
}

/// Orquestador común del runtime de `skillc` (C4.03).
pub struct SkillEngine {
    state_store: StateStore,
    verifiers: RuntimeVerifierRegistry,
    adapters: Vec<Box<dyn UnitExecutorAdapter>>,
}

impl std::fmt::Debug for SkillEngine {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        let adapter_names: Vec<&str> = self.adapters.iter().map(|a| a.name()).collect();
        f.debug_struct("SkillEngine")
            .field("state_store", &self.state_store)
            .field("verifiers", &self.verifiers)
            .field("adapters", &adapter_names)
            .finish()
    }
}

impl SkillEngine {
    /// Crea un orquestador con los adaptadores por defecto (`SkillProgramAdapter::unconfigured`,
    /// `SubprocessAdapter::new`, `LlmAdapter::new`, `AgentX5Adapter`).
    #[must_use]
    pub fn new(state_store: StateStore, verifiers: RuntimeVerifierRegistry) -> Self {
        Self {
            state_store,
            verifiers,
            adapters: vec![
                Box::new(SkillProgramAdapter::unconfigured()),
                Box::new(SubprocessAdapter::new()),
                Box::new(LlmAdapter::new()),
                Box::new(AgentX5Adapter),
            ],
        }
    }

    /// Reemplaza la lista de adaptadores (p. ej. `DockerC1RuntimeRunner`, `LocalC1ProgramRunner` o `LlmAdapter`).
    #[must_use]
    pub fn with_adapters(
        state_store: StateStore,
        verifiers: RuntimeVerifierRegistry,
        adapters: Vec<Box<dyn UnitExecutorAdapter>>,
    ) -> Self {
        Self {
            state_store,
            verifiers,
            adapters,
        }
    }

    /// Acceso de solo lectura al [`StateStore`] subyacente.
    #[must_use]
    pub const fn state_store(&self) -> &StateStore {
        &self.state_store
    }

    /// Registra una habilidad desde `skill_dir`, verificando `SKILL.md`, artefactos SHA-256,
    /// compatibilidad de adaptadores y DAG, y la persiste atómicamente en `.skillc/`.
    ///
    /// # Errors
    /// Devuelve [`EngineError::Manifest`] o [`EngineError::State`].
    pub fn register_skill(&self, skill_dir: &Path) -> Result<RegisteredSkill, EngineError> {
        let (manifest, _registry) =
            SkillManifest::load_and_verify(skill_dir).map_err(EngineError::Manifest)?;
        let manifest_sha256 = manifest.canonical_sha256().map_err(EngineError::Manifest)?;
        let registered = RegisteredSkill {
            source_dir: skill_dir.to_path_buf(),
            manifest_sha256,
            manifest,
        };
        let skill_id = registered.manifest.skill_id.clone();
        let to_store = registered.clone();
        self.state_store
            .update(|st| {
                st.skills.insert(skill_id, to_store);
            })
            .map_err(EngineError::State)?;
        Ok(registered)
    }

    /// Aplica un evento de invalidación selectiva sobre la caché exacta de `skill_id` (o todas si `None`).
    ///
    /// C4.06 §3.3: adquiere el mismo bloqueo de ejecución (`acquire_execution_lock`) que `execute()`
    /// para impedir que una ejecución concurrente restaure entradas recién invalidadas.
    ///
    /// # Errors
    /// Devuelve [`EngineError::State`] si una ejecución está activa (`Locked`) o falla el disco.
    pub fn invalidate_cache(
        &self,
        skill_id: Option<&str>,
        event: &ChangeEvent,
    ) -> Result<usize, EngineError> {
        let _locks = if let Some(id) = skill_id {
            vec![
                self.state_store
                    .acquire_execution_lock(id)
                    .map_err(EngineError::State)?,
            ]
        } else {
            let state = self.state_store.load().map_err(EngineError::State)?;
            let mut locks = Vec::new();
            for id in state.skills.keys() {
                locks.push(
                    self.state_store
                        .acquire_execution_lock(id)
                        .map_err(EngineError::State)?,
                );
            }
            locks
        };

        self.state_store
            .update(|st| {
                let mut total = 0usize;
                match skill_id {
                    Some(id) => {
                        if let Some(cache) = st.caches.get_mut(id) {
                            total += cache.apply_change(event);
                        }
                    }
                    None => {
                        for cache in st.caches.values_mut() {
                            total += cache.apply_change(event);
                        }
                    }
                }
                total
            })
            .map_err(EngineError::State)
    }

    /// Planifica la estrategia óptima admisible para `skill_id` bajo `policy`, `horizon` y la
    /// **disponibilidad efectiva** de los adaptadores y cachés vigentes (C4.03 P1).
    ///
    /// # Errors
    /// Devuelve [`EngineError`] si la habilidad no existe, la política bloquea o el optimizador falla.
    pub fn plan(
        &self,
        skill_id: &str,
        request: &SkillRequest,
        policy: &RuntimePolicy,
        horizon: u64,
        external_state: &BTreeMap<String, String>,
    ) -> Result<PlannedExecution, EngineError> {
        let (state, _) = self
            .state_store
            .load_and_sanitize(policy)
            .map_err(EngineError::State)?;
        let registered = state
            .skills
            .get(skill_id)
            .ok_or_else(|| EngineError::SkillNotRegistered(skill_id.to_string()))?;
        let cache = state.caches.get(skill_id);
        let provider = StaticStateProvider::new(external_state.clone());
        self.plan_registered(registered, request, policy, horizon, &provider, cache, 0)
    }

    /// Ejecuta `skill_id` con una instantánea estática de estado externo.
    ///
    /// # Errors
    /// Devuelve [`EngineError`] ante errores estructurales o bloqueo concurrente.
    #[allow(clippy::too_many_arguments)]
    pub fn execute(
        &self,
        skill_id: &str,
        request: &SkillRequest,
        policy: &RuntimePolicy,
        horizon: u64,
        external_state: &BTreeMap<String, String>,
        now_epoch_secs: u64,
        precomputed_plan: Option<&PlanBinding>,
    ) -> Result<ExecutionResult, EngineError> {
        let provider = StaticStateProvider::new(external_state.clone());
        self.execute_with_provider(
            skill_id,
            request,
            policy,
            horizon,
            &provider,
            now_epoch_secs,
            precomputed_plan,
        )
    }

    /// Ejecuta `skill_id` serializando ejecuciones mutantes sobre el ámbito de caché (`acquire_execution_lock`)
    /// y usando un [`ExternalStateProvider`] real para TOCTOU (C4.03 P1).
    ///
    /// # Errors
    /// Devuelve [`EngineError`] ante errores estructurales o bloqueo concurrente (`StateError::Locked`).
    #[allow(clippy::too_many_arguments)]
    pub fn execute_with_provider(
        &self,
        skill_id: &str,
        request: &SkillRequest,
        policy: &RuntimePolicy,
        horizon: u64,
        provider: &dyn ExternalStateProvider,
        now_epoch_secs: u64,
        precomputed_plan: Option<&PlanBinding>,
    ) -> Result<ExecutionResult, EngineError> {
        // Serializar ejecuciones sobre la misma habilidad para evitar sobrescrituras concurrentes de caché
        let _exec_lock = self
            .state_store
            .acquire_execution_lock(skill_id)
            .map_err(EngineError::State)?;

        let (state, _restore_reports) = self
            .state_store
            .load_and_sanitize(policy)
            .map_err(EngineError::State)?;
        let registered = state
            .skills
            .get(skill_id)
            .cloned()
            .ok_or_else(|| EngineError::SkillNotRegistered(skill_id.to_string()))?;

        let mut cache = state
            .caches
            .get(skill_id)
            .cloned()
            .unwrap_or_else(ExactCacheStore::new);
        cache.sanitize_after_restore(&policy.authorized_verifiers);

        let planned = self.plan_registered(
            &registered,
            request,
            policy,
            horizon,
            provider,
            Some(&cache),
            now_epoch_secs,
        )?;

        let (binding, authorized_view) = match planned {
            PlannedExecution::Abstained { outcome } => {
                return self.finish_non_exec(
                    &registered,
                    ExecutionStatus::Abstained,
                    format!("optimizador abstuvo: {:?}", outcome.decision),
                    precomputed_plan,
                );
            }
            PlannedExecution::Selected {
                binding,
                authorized_view,
                ..
            } => (binding, authorized_view),
        };

        if let Some(expected_plan) = precomputed_plan {
            if let Err(reason) = expected_plan.verify_current(&binding) {
                return self.finish_non_exec(
                    &registered,
                    ExecutionStatus::Rejected,
                    format!("plan obsoleto rechazado antes de ejecutar: {reason}"),
                    Some(&binding),
                );
            }
        }

        let topo_run = self.run_topological_plan(
            &registered,
            &authorized_view,
            &binding,
            request,
            policy,
            provider,
            now_epoch_secs,
            &mut cache,
        )?;

        let total_tokens: u64 = topo_run.attempts.iter().map(|a| a.tokens_used).sum();
        let cost = aggregate_costs(&topo_run.attempts);
        let latency_ms: u64 = topo_run.timings.context_materialization_ms
            + topo_run.timings.cache_lookup_ms
            + topo_run.timings.verification_ms
            + topo_run.timings.execution_ms;
        let execution_mode = dominant_mode(&topo_run.outputs, &topo_run.attempts);

        let record = ExecutionRecord {
            run_id: unique_run_id(skill_id, now_epoch_secs),
            skill_id: skill_id.to_string(),
            status: topo_run.status,
            execution_mode,
            plan_binding: (*binding).clone(),
            strategies: binding.selected_strategies,
            attempts: topo_run.attempts,
            total_tokens,
            total_cost_usd: cost.incurred_usd,
            cost,
            phase_timings_ms: topo_run.timings,
            effects_audit: topo_run.effects_audit,
            latency_ms,
            explanation: topo_run.notes.join("; "),
        };

        self.persist_run(record.clone(), Some((skill_id.to_string(), cache)))?;

        Ok(ExecutionResult {
            status: topo_run.status,
            execution_mode,
            unit_outputs: topo_run.outputs,
            record,
        })
    }

    fn finish_non_exec(
        &self,
        registered: &RegisteredSkill,
        status: ExecutionStatus,
        explanation: String,
        binding: Option<&PlanBinding>,
    ) -> Result<ExecutionResult, EngineError> {
        let record = build_non_exec_record(registered, status, explanation, binding);
        self.persist_run(record.clone(), None)?;
        Ok(ExecutionResult {
            status,
            execution_mode: ExecutionMode::Unconfigured,
            unit_outputs: BTreeMap::new(),
            record,
        })
    }

    #[allow(clippy::too_many_arguments)]
    fn plan_registered(
        &self,
        registered: &RegisteredSkill,
        request: &SkillRequest,
        policy: &RuntimePolicy,
        horizon: u64,
        provider: &dyn ExternalStateProvider,
        cache: Option<&ExactCacheStore>,
        now_epoch_secs: u64,
    ) -> Result<PlannedExecution, EngineError> {
        let manifest = &registered.manifest;
        let policy_view = policy
            .authorize_and_filter(manifest)
            .map_err(EngineError::PolicyBlocked)?;

        let semantic_key = request.semantic_sha256().map_err(EngineError::Manifest)?;
        let observed_all = provider.observe_all();

        let (mut filtered_view, cache_only_backings) = self.filter_by_availability(
            registered,
            &policy_view,
            request,
            &semantic_key,
            policy,
            &observed_all,
            cache,
            now_epoch_secs,
            true,
        )?;

        let units: Vec<UnitId> = manifest.units.iter().map(|u| u.id.clone()).collect();
        let mut problem = OptimizationProblem {
            units,
            horizon: horizon.max(1),
            min_quality: manifest.default_constraints.min_quality,
            min_coverage: manifest.default_constraints.min_coverage,
            max_latency_p95_ms: manifest.default_constraints.max_latency_p95_ms,
            confidence_z: manifest.default_constraints.confidence_z,
            required_validity_domain: Some(manifest.validity_domain.clone()),
            cascades: filtered_view.admissible_cascades.clone(),
            reuse_specs: filtered_view.admissible_reuse_specs.clone(),
            interactions: Vec::new(),
        };

        let mut outcome = optimize(&filtered_view.registry, &problem)
            .map_err(|e| EngineError::Optimizer(e.to_string()))?;

        // C4.04 §5: impedir que un ejecutor disponible SOLO por hit de caché sea elegido como Single/Cascade
        if !cache_only_backings.is_empty()
            && uses_cache_only_directly(&outcome, &cache_only_backings)
        {
            let (strict_view, _) = self.filter_by_availability(
                registered,
                &policy_view,
                request,
                &semantic_key,
                policy,
                &observed_all,
                cache,
                now_epoch_secs,
                false,
            )?;
            problem
                .cascades
                .clone_from(&strict_view.admissible_cascades);
            problem
                .reuse_specs
                .clone_from(&strict_view.admissible_reuse_specs);
            outcome = optimize(&strict_view.registry, &problem)
                .map_err(|e| EngineError::Optimizer(e.to_string()))?;
            filtered_view = strict_view;
        }

        match &outcome.decision {
            Decision::Abstain(_) => Ok(PlannedExecution::Abstained { outcome }),
            Decision::Selected(plan) => {
                let constraints = PlanConstraintsDigestInput {
                    horizon: problem.horizon,
                    min_quality: problem.min_quality,
                    min_coverage: problem.min_coverage,
                    max_latency_p95_ms: problem.max_latency_p95_ms,
                    confidence_z: problem.confidence_z,
                };
                let ext_sha = hash_external_state(&observed_all)?;
                let binding = PlanBinding::build(
                    manifest,
                    policy,
                    request,
                    constraints,
                    plan.strategy.clone(),
                    ext_sha,
                )
                .map_err(EngineError::Manifest)?;
                Ok(PlannedExecution::Selected {
                    binding: Box::new(binding),
                    outcome,
                    authorized_view: Box::new(filtered_view),
                })
            }
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn filter_by_availability(
        &self,
        registered: &RegisteredSkill,
        policy_view: &AuthorizedManifestView,
        request: &SkillRequest,
        semantic_key: &str,
        policy: &RuntimePolicy,
        observed_all: &BTreeMap<String, String>,
        cache: Option<&ExactCacheStore>,
        now_epoch_secs: u64,
        include_cache_only: bool,
    ) -> Result<(AuthorizedManifestView, BTreeSet<ExecutorId>), EngineError> {
        let mut available_ids = BTreeSet::new();
        let mut cache_hit_backings = BTreeSet::new();

        for mex in &registered.manifest.executors {
            if !policy_view.admissible_executors.contains(&mex.executor.id) {
                continue;
            }
            if let Some(adapter) = self.adapters.iter().find(|a| a.supports(&mex.adapter)) {
                if adapter.is_available(
                    &mex.executor.unit_id,
                    semantic_key,
                    &request.request_id,
                    mex,
                    policy,
                ) {
                    available_ids.insert(mex.executor.id.clone());
                }
            }
        }

        // Distinguir hit de caché válido cuando el backing no está disponible directamente
        if include_cache_only {
            if let Some(store) = cache {
                let mut probe_store = store.clone();
                for reuse in &policy_view.admissible_reuse_specs {
                    if available_ids.contains(&reuse.backing_executor) {
                        continue;
                    }
                    if let Some(unit) = policy_view.registry.unit(&reuse.unit_id) {
                        let rel_deps = relevant_dep_ids(unit, reuse);
                        let rel_state = filter_state_map(observed_all, &rel_deps);
                        if let Ok(ki) = build_validity_key_input(
                            registered,
                            unit,
                            &reuse.backing_executor,
                            request,
                            policy,
                            &BTreeMap::new(),
                            &rel_state,
                        ) {
                            let key_sha = canonical_validity_key(&ki);
                            if matches!(
                                probe_store.lookup_and_verify(&key_sha, &rel_state, now_epoch_secs),
                                LookupResult::Hit { .. }
                            ) {
                                cache_hit_backings.insert(reuse.backing_executor.clone());
                            }
                        }
                    }
                }
            }
        }

        let mut reg = CapabilityRegistry::new();
        for unit in &registered.manifest.units {
            reg.register_unit(unit.clone())
                .map_err(|e| EngineError::Optimizer(e.to_string()))?;
        }
        let mut kept_executors = BTreeSet::new();
        for mex in &registered.manifest.executors {
            if available_ids.contains(&mex.executor.id)
                || cache_hit_backings.contains(&mex.executor.id)
            {
                reg.register_executor(mex.executor.clone())
                    .map_err(|e| EngineError::Optimizer(e.to_string()))?;
                kept_executors.insert(mex.executor.id.clone());
            }
        }

        let admissible_cascades = policy_view
            .admissible_cascades
            .iter()
            .filter(|c| available_ids.contains(&c.primary) && available_ids.contains(&c.fallback))
            .cloned()
            .collect();
        let admissible_reuse_specs = policy_view
            .admissible_reuse_specs
            .iter()
            .filter(|r| {
                available_ids.contains(&r.backing_executor)
                    || cache_hit_backings.contains(&r.backing_executor)
            })
            .cloned()
            .collect();

        Ok((
            AuthorizedManifestView {
                registry: reg,
                admissible_executors: kept_executors,
                excluded_executors: policy_view.excluded_executors.clone(),
                admissible_cascades,
                admissible_reuse_specs,
            },
            cache_hit_backings,
        ))
    }

    #[allow(clippy::too_many_arguments)]
    fn run_topological_plan(
        &self,
        registered: &RegisteredSkill,
        authorized_view: &AuthorizedManifestView,
        binding: &PlanBinding,
        request: &SkillRequest,
        policy: &RuntimePolicy,
        provider: &dyn ExternalStateProvider,
        now_epoch_secs: u64,
        cache: &mut ExactCacheStore,
    ) -> Result<TopologicalRun, EngineError> {
        let topo = authorized_view
            .registry
            .topological_order()
            .map_err(|e| EngineError::Optimizer(e.to_string()))?;
        let semantic_key = request.semantic_sha256().map_err(EngineError::Manifest)?;

        let before_snap = snapshot_directory(&registered.source_dir);
        let mut outputs: BTreeMap<UnitId, UnitExecutionOutput> = BTreeMap::new();
        let mut upstream_payloads: BTreeMap<UnitId, String> = BTreeMap::new();
        let mut attempts: Vec<ExecutionAttempt> = Vec::new();
        let mut timings = PhaseTimingsMs::default();
        let mut final_status = ExecutionStatus::Completed;
        let mut notes = Vec::new();

        for unit_id in topo {
            let Some(unit) = authorized_view.registry.unit(&unit_id) else {
                continue;
            };
            let Some(strategy) = binding.selected_strategies.get(&unit_id) else {
                final_status = ExecutionStatus::Abstained;
                notes.push(format!("sin estrategia para unidad '{unit_id}'"));
                break;
            };

            let step_res = self.execute_unit_strategy(
                registered,
                unit,
                strategy,
                request,
                &semantic_key,
                policy,
                &upstream_payloads,
                provider,
                now_epoch_secs,
                cache,
                &mut attempts,
                &mut timings,
            );

            match step_res {
                Ok(out) => {
                    notes.extend(out.notes.iter().cloned());
                    upstream_payloads.insert(unit_id.clone(), out.payload.clone());
                    outputs.insert(unit_id, out);
                }
                Err((status, msg)) => {
                    final_status = status;
                    notes.push(msg);
                    break;
                }
            }
        }
        let after_snap = snapshot_directory(&registered.source_dir);
        let effects_audit = build_effects_audit(
            policy,
            &registered.manifest,
            &before_snap,
            &after_snap,
            &outputs,
        );
        if !effects_audit.violations.is_empty() && final_status == ExecutionStatus::Completed {
            final_status = ExecutionStatus::EffectsViolation;
            notes.push(format!(
                "auditoría de efectos detectó infracciones: {:?}",
                effects_audit.violations
            ));
        }
        Ok(TopologicalRun {
            status: final_status,
            outputs,
            attempts,
            timings,
            effects_audit,
            notes,
        })
    }

    #[allow(clippy::too_many_arguments)]
    fn execute_unit_strategy(
        &self,
        registered: &RegisteredSkill,
        unit: &ExecutionUnit,
        strategy: &UnitStrategy,
        request: &SkillRequest,
        semantic_key: &str,
        policy: &RuntimePolicy,
        all_upstream: &BTreeMap<UnitId, String>,
        provider: &dyn ExternalStateProvider,
        now_epoch_secs: u64,
        cache: &mut ExactCacheStore,
        attempts: &mut Vec<ExecutionAttempt>,
        timings: &mut PhaseTimingsMs,
    ) -> Result<UnitExecutionOutput, (ExecutionStatus, String)> {
        match strategy {
            UnitStrategy::Single { executor_id } => {
                let res = self.run_single_executor(
                    registered,
                    unit,
                    executor_id,
                    request,
                    semantic_key,
                    policy,
                    all_upstream,
                    provider,
                    timings,
                );
                match res {
                    Ok(out) => {
                        let ver = self.verify_payload_against_manifest(
                            &registered.manifest,
                            &out.payload,
                            timings,
                        );
                        let st = if ver.is_ok() {
                            ExecutionStatus::Completed
                        } else {
                            ExecutionStatus::VerificationFailed
                        };
                        attempts.push(attempt_from_output(unit, executor_id, "single", st, &out));
                        ver?;
                        Ok(out)
                    }
                    Err((status, msg)) => {
                        attempts.push(attempt_from_error(
                            unit,
                            executor_id,
                            "single",
                            status,
                            &msg,
                        ));
                        Err((status, msg))
                    }
                }
            }
            UnitStrategy::Cascade {
                cascade_id,
                primary,
                fallback,
            } => self.run_cascade_strategy(
                registered,
                unit,
                cascade_id,
                primary,
                fallback,
                request,
                semantic_key,
                policy,
                all_upstream,
                provider,
                attempts,
                timings,
            ),
            UnitStrategy::Cached { cache_id, backing } => self.run_cached_strategy(
                registered,
                unit,
                cache_id,
                backing,
                request,
                semantic_key,
                policy,
                all_upstream,
                provider,
                now_epoch_secs,
                cache,
                attempts,
                timings,
            ),
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn run_cascade_strategy(
        &self,
        registered: &RegisteredSkill,
        unit: &ExecutionUnit,
        cascade_id: &str,
        primary: &ExecutorId,
        fallback: &ExecutorId,
        request: &SkillRequest,
        semantic_key: &str,
        policy: &RuntimePolicy,
        all_upstream: &BTreeMap<UnitId, String>,
        provider: &dyn ExternalStateProvider,
        attempts: &mut Vec<ExecutionAttempt>,
        timings: &mut PhaseTimingsMs,
    ) -> Result<UnitExecutionOutput, (ExecutionStatus, String)> {
        let primary_may_mutate = registered
            .manifest
            .manifest_executor(primary)
            .is_some_and(executor_may_mutate);

        let primary_res = self.run_single_executor(
            registered,
            unit,
            primary,
            request,
            semantic_key,
            policy,
            all_upstream,
            provider,
            timings,
        );
        match primary_res {
            Ok(mut out) => {
                if self
                    .verify_payload_against_manifest(&registered.manifest, &out.payload, timings)
                    .is_ok()
                {
                    out.notes
                        .push(format!("cascade:{cascade_id}:resolved_by_primary"));
                    attempts.push(attempt_from_output(
                        unit,
                        primary,
                        "cascade_primary",
                        ExecutionStatus::Completed,
                        &out,
                    ));
                    return Ok(out);
                }
                attempts.push(attempt_from_output(
                    unit,
                    primary,
                    "cascade_primary",
                    ExecutionStatus::VerificationFailed,
                    &out,
                ));
                if primary_may_mutate {
                    return Err((
                        ExecutionStatus::EffectsViolation,
                        format!(
                            "cascade:{cascade_id}: no se escala tras posible efecto parcial del primario mutante '{primary}'"
                        ),
                    ));
                }
            }
            Err((status, msg)) => {
                attempts.push(attempt_from_error(
                    unit,
                    primary,
                    "cascade_primary",
                    status,
                    &msg,
                ));
                if primary_may_mutate {
                    return Err((
                        ExecutionStatus::EffectsViolation,
                        format!(
                            "cascade:{cascade_id}: no se escala tras fallo de primario mutante '{primary}': {msg}"
                        ),
                    ));
                }
            }
        }

        self.run_cascade_fallback(
            registered,
            unit,
            cascade_id,
            fallback,
            request,
            semantic_key,
            policy,
            all_upstream,
            provider,
            attempts,
            timings,
        )
    }

    #[allow(clippy::too_many_arguments)]
    fn run_cascade_fallback(
        &self,
        registered: &RegisteredSkill,
        unit: &ExecutionUnit,
        cascade_id: &str,
        fallback: &ExecutorId,
        request: &SkillRequest,
        semantic_key: &str,
        policy: &RuntimePolicy,
        all_upstream: &BTreeMap<UnitId, String>,
        provider: &dyn ExternalStateProvider,
        attempts: &mut Vec<ExecutionAttempt>,
        timings: &mut PhaseTimingsMs,
    ) -> Result<UnitExecutionOutput, (ExecutionStatus, String)> {
        let fb_res = self.run_single_executor(
            registered,
            unit,
            fallback,
            request,
            semantic_key,
            policy,
            all_upstream,
            provider,
            timings,
        );
        match fb_res {
            Ok(mut fb_out) => {
                let ver = self.verify_payload_against_manifest(
                    &registered.manifest,
                    &fb_out.payload,
                    timings,
                );
                let st = if ver.is_ok() {
                    ExecutionStatus::Completed
                } else {
                    ExecutionStatus::VerificationFailed
                };
                fb_out
                    .notes
                    .push(format!("cascade:{cascade_id}:escalated_to_fallback"));
                attempts.push(attempt_from_output(
                    unit,
                    fallback,
                    "cascade_fallback",
                    st,
                    &fb_out,
                ));
                ver?;
                Ok(fb_out)
            }
            Err((status, msg)) => {
                attempts.push(attempt_from_error(
                    unit,
                    fallback,
                    "cascade_fallback",
                    status,
                    &msg,
                ));
                Err((status, msg))
            }
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn run_cached_strategy(
        &self,
        registered: &RegisteredSkill,
        unit: &ExecutionUnit,
        cache_id: &str,
        backing: &ExecutorId,
        request: &SkillRequest,
        semantic_key: &str,
        policy: &RuntimePolicy,
        all_upstream: &BTreeMap<UnitId, String>,
        provider: &dyn ExternalStateProvider,
        now_epoch_secs: u64,
        cache: &mut ExactCacheStore,
        attempts: &mut Vec<ExecutionAttempt>,
        timings: &mut PhaseTimingsMs,
    ) -> Result<UnitExecutionOutput, (ExecutionStatus, String)> {
        let reuse_spec: &ReuseSpec = registered
            .manifest
            .reuse_specs
            .iter()
            .find(|r| r.id == cache_id && r.unit_id == unit.id)
            .ok_or_else(|| {
                (
                    ExecutionStatus::Rejected,
                    format!("reuse_spec '{cache_id}' no encontrado en el manifiesto"),
                )
            })?;

        let rel_deps = relevant_dep_ids(unit, reuse_spec);
        let obs_check = provider.observe(&rel_deps);
        let allowed_upstream = filter_upstream_for_unit(unit, all_upstream);

        let key_input = build_validity_key_input(
            registered,
            unit,
            backing,
            request,
            policy,
            &allowed_upstream,
            &obs_check,
        )
        .map_err(|e| (ExecutionStatus::Rejected, e.to_string()))?;
        let key_sha = canonical_validity_key(&key_input);

        if let Some(hit_out) = self.try_cache_hit(
            registered,
            unit,
            cache_id,
            backing,
            &key_sha,
            &rel_deps,
            &obs_check,
            provider,
            now_epoch_secs,
            cache,
            attempts,
            timings,
        ) {
            return Ok(hit_out);
        }

        let backing_res = self.run_single_executor(
            registered,
            unit,
            backing,
            request,
            semantic_key,
            policy,
            all_upstream,
            provider,
            timings,
        );
        let mut out = match backing_res {
            Ok(o) => o,
            Err((st, msg)) => {
                attempts.push(attempt_from_error(unit, backing, "cache_backing", st, &msg));
                return Err((st, msg));
            }
        };

        let receipt =
            match self.verify_payload_against_manifest(&registered.manifest, &out.payload, timings)
            {
                Ok(r) => r,
                Err((st, msg)) => {
                    attempts.push(attempt_from_output(
                        unit,
                        backing,
                        "cache_backing",
                        st,
                        &out,
                    ));
                    return Err((st, msg));
                }
            };

        if let Some(first_receipt) = receipt {
            store_cache_entry(
                cache,
                unit,
                reuse_spec,
                &key_input,
                &obs_check,
                policy,
                first_receipt,
                &mut out,
                provider,
                &rel_deps,
                now_epoch_secs,
                cache_id,
            );
        }

        attempts.push(attempt_from_output(
            unit,
            backing,
            "cache_backing",
            ExecutionStatus::Completed,
            &out,
        ));
        Ok(out)
    }

    #[allow(clippy::too_many_arguments)]
    fn try_cache_hit(
        &self,
        registered: &RegisteredSkill,
        unit: &ExecutionUnit,
        cache_id: &str,
        backing: &ExecutorId,
        key_sha: &str,
        rel_deps: &BTreeSet<String>,
        obs_check: &BTreeMap<String, String>,
        provider: &dyn ExternalStateProvider,
        now_epoch_secs: u64,
        cache: &mut ExactCacheStore,
        attempts: &mut Vec<ExecutionAttempt>,
        timings: &mut PhaseTimingsMs,
    ) -> Option<UnitExecutionOutput> {
        let t_lookup = Instant::now();
        let LookupResult::Hit {
            payload,
            source_mode,
            snapshot,
        } = cache.lookup_and_verify(key_sha, obs_check, now_epoch_secs)
        else {
            timings.cache_lookup_ms = timings
                .cache_lookup_ms
                .saturating_add(u64::try_from(t_lookup.elapsed().as_millis()).unwrap_or(u64::MAX));
            return None;
        };
        let obs_use = provider.observe(rel_deps);
        let toctou_ok = cache.reverify_before_commit(&snapshot, &obs_use).is_ok();
        let lookup_ms = u64::try_from(t_lookup.elapsed().as_millis()).unwrap_or(u64::MAX);
        timings.cache_lookup_ms = timings.cache_lookup_ms.saturating_add(lookup_ms);

        if toctou_ok
            && self
                .verify_payload_against_manifest(&registered.manifest, &payload, timings)
                .is_ok()
        {
            let hit_out = UnitExecutionOutput {
                payload,
                mode: source_mode,
                tokens_used: 0,
                historical_replayed_tokens: 0,
                cost_usd: 0.0,
                historical_replayed_usd: 0.0,
                latency_ms: lookup_ms,
                cache_hit: true,
                effects_audit: None,
                notes: vec![format!("x0_cache_hit:{cache_id}:origin={source_mode:?}")],
            };
            attempts.push(attempt_from_output(
                unit,
                backing,
                "cache_hit",
                ExecutionStatus::Completed,
                &hit_out,
            ));
            return Some(hit_out);
        }
        None
    }

    #[allow(clippy::too_many_arguments)]
    fn run_single_executor(
        &self,
        registered: &RegisteredSkill,
        unit: &ExecutionUnit,
        executor_id: &ExecutorId,
        request: &SkillRequest,
        semantic_key: &str,
        policy: &RuntimePolicy,
        all_upstream: &BTreeMap<UnitId, String>,
        provider: &dyn ExternalStateProvider,
        timings: &mut PhaseTimingsMs,
    ) -> Result<UnitExecutionOutput, (ExecutionStatus, String)> {
        let mex = registered
            .manifest
            .manifest_executor(executor_id)
            .ok_or_else(|| {
                (
                    ExecutionStatus::Rejected,
                    format!("ejecutor '{executor_id}' no encontrado en el manifiesto"),
                )
            })?;

        let Some(adapter) = self.adapters.iter().find(|a| a.supports(&mex.adapter)) else {
            return Err((
                ExecutionStatus::Abstained,
                format!(
                    "sin adaptador registrado para '{}'",
                    mex.adapter.kind_name()
                ),
            ));
        };

        let t_ctx = Instant::now();
        let context = materialize_context(unit, mex, request, all_upstream, provider);
        timings.context_materialization_ms = timings
            .context_materialization_ms
            .saturating_add(u64::try_from(t_ctx.elapsed().as_millis()).unwrap_or(u64::MAX));

        let input = UnitExecutionInput {
            skill_dir: &registered.source_dir,
            unit,
            manifest_executor: mex,
            request,
            semantic_request_sha256: semantic_key,
            context,
            policy,
        };

        let t_exec = Instant::now();
        let res = adapter
            .execute(&input)
            .map_err(|err| (adapter_err_to_status(&err), err.to_string()));
        let elapsed = u64::try_from(t_exec.elapsed().as_millis()).unwrap_or(u64::MAX);
        timings.execution_ms = timings.execution_ms.saturating_add(elapsed);
        res
    }

    fn verify_payload_against_manifest(
        &self,
        manifest: &SkillManifest,
        payload: &str,
        timings: &mut PhaseTimingsMs,
    ) -> Result<Option<ContractVerificationReceipt>, (ExecutionStatus, String)> {
        let t_ver = Instant::now();
        let mut first_receipt = None;
        for vid in &manifest.requested_verifiers {
            let receipt = self.verifiers.verify(vid, payload).map_err(|reason| {
                timings.verification_ms = timings
                    .verification_ms
                    .saturating_add(u64::try_from(t_ver.elapsed().as_millis()).unwrap_or(u64::MAX));
                (
                    ExecutionStatus::VerificationFailed,
                    format!("verificador '{vid}' rechazó salida: {reason}"),
                )
            })?;
            if first_receipt.is_none() {
                first_receipt = Some(receipt);
            }
        }
        timings.verification_ms = timings
            .verification_ms
            .saturating_add(u64::try_from(t_ver.elapsed().as_millis()).unwrap_or(u64::MAX));
        Ok(first_receipt)
    }

    fn persist_run(
        &self,
        record: ExecutionRecord,
        updated_cache: Option<(String, ExactCacheStore)>,
    ) -> Result<(), EngineError> {
        self.state_store
            .update(|st| {
                if let Some((scope, cache)) = updated_cache {
                    st.caches.insert(scope, cache);
                }
                st.runs.push(record);
            })
            .map_err(EngineError::State)
    }
}

/// Materializa el [`MaterializedContext`] aplicando `ContextPlan` y filtrando `upstream_outputs`
/// exclusivamente a las dependencias declaradas en `unit.depends_on` (C4.03 P1).
#[must_use]
pub fn materialize_context(
    unit: &ExecutionUnit,
    mex: &ManifestExecutor,
    request: &SkillRequest,
    all_upstream: &BTreeMap<UnitId, String>,
    provider: &dyn ExternalStateProvider,
) -> MaterializedContext {
    let included_upstream = filter_upstream_for_unit(unit, all_upstream);
    let observed_all = provider.observe_all();

    let Some(plan) = &mex.executor.context_plan else {
        let unit_deps: BTreeSet<String> = unit
            .info_dependencies
            .iter()
            .map(|d| d.dep_id.clone())
            .collect();
        let included_external_state = if unit_deps.is_empty() {
            observed_all
        } else {
            filter_state_map(&observed_all, &unit_deps)
        };
        return MaterializedContext {
            plan_id: None,
            included_inputs: request.input_json.clone(),
            included_external_state,
            included_upstream,
            omitted_keys: Vec::new(),
        };
    };

    let mut allowed_deps: BTreeSet<String> = plan.included_deps.iter().cloned().collect();
    for dep in &unit.info_dependencies {
        if dep.class == ContextClass::Mandatory {
            allowed_deps.insert(dep.dep_id.clone());
        }
    }
    let excluded_set: BTreeSet<&str> = plan.excluded_deps.iter().map(String::as_str).collect();

    let mut included_external_state = BTreeMap::new();
    let mut omitted_keys = Vec::new();
    for (k, v) in &observed_all {
        if excluded_set.contains(k.as_str()) || !allowed_deps.contains(k) {
            omitted_keys.push(k.clone());
        } else {
            included_external_state.insert(k.clone(), v.clone());
        }
    }

    let included_inputs = match &request.input_json {
        Value::Object(map) => {
            let mut filtered = serde_json::Map::new();
            for (k, v) in map {
                let prefixed = format!("input.{k}");
                if excluded_set.contains(k.as_str()) || excluded_set.contains(prefixed.as_str()) {
                    omitted_keys.push(prefixed);
                } else {
                    filtered.insert(k.clone(), v.clone());
                }
            }
            Value::Object(filtered)
        }
        other => other.clone(),
    };

    MaterializedContext {
        plan_id: Some(plan.id.clone()),
        included_inputs,
        included_external_state,
        included_upstream,
        omitted_keys,
    }
}

#[allow(clippy::too_many_arguments)]
fn store_cache_entry(
    cache: &mut ExactCacheStore,
    unit: &ExecutionUnit,
    reuse_spec: &ReuseSpec,
    key_input: &ValidityKeyInput,
    obs_check: &BTreeMap<String, String>,
    policy: &RuntimePolicy,
    receipt: ContractVerificationReceipt,
    out: &mut UnitExecutionOutput,
    provider: &dyn ExternalStateProvider,
    rel_deps: &BTreeSet<String>,
    now_epoch_secs: u64,
    cache_id: &str,
) {
    let obs_commit = provider.observe(rel_deps);
    // C4.04 §3: impedir vincular una clave calculada sobre v1 con una instantánea observada en v2
    if obs_commit != *obs_check {
        out.notes
            .push(format!("x0_cache_store_aborted_state_drifted:{cache_id}"));
        return;
    }
    let snapshot = SnapshotToken {
        captured_at_epoch_secs: now_epoch_secs,
        state_digests: obs_commit,
    };
    let tracked_targets = unit
        .info_dependencies
        .iter()
        .map(|d| d.target.clone())
        .collect();
    match cache.insert_verified(VerifiedInsertRequest {
        unit,
        contract: &reuse_spec.validity,
        key_input,
        authorized_permissions: &policy.principal_scope,
        verification_receipt: receipt,
        payload: out.payload.clone(),
        source_mode: out.mode,
        snapshot,
        created_at_epoch_secs: now_epoch_secs,
        tracked_targets,
    }) {
        Ok(_) => out.notes.push(format!("x0_cache_miss_stored:{cache_id}")),
        Err(rej) => out
            .notes
            .push(format!("x0_cache_store_rejected:{cache_id}:{rej:?}")),
    }
}

fn filter_upstream_for_unit(
    unit: &ExecutionUnit,
    all_upstream: &BTreeMap<UnitId, String>,
) -> BTreeMap<UnitId, String> {
    unit.depends_on
        .iter()
        .filter_map(|dep_id| {
            all_upstream
                .get(dep_id)
                .map(|v| (dep_id.clone(), v.clone()))
        })
        .collect()
}

fn relevant_dep_ids(unit: &ExecutionUnit, reuse_spec: &ReuseSpec) -> BTreeSet<String> {
    let mut ids: BTreeSet<String> = unit
        .info_dependencies
        .iter()
        .filter(|d| d.class != ContextClass::Redundant)
        .map(|d| d.dep_id.clone())
        .collect();
    for k in &reuse_spec.validity.key_deps {
        ids.insert(k.clone());
    }
    ids
}

fn filter_state_map(
    state: &BTreeMap<String, String>,
    keys: &BTreeSet<String>,
) -> BTreeMap<String, String> {
    keys.iter()
        .filter_map(|k| state.get(k).map(|v| (k.clone(), v.clone())))
        .collect()
}

fn executor_may_mutate(mex: &ManifestExecutor) -> bool {
    mex.executor.profile.effects_potential.iter().any(|e| {
        matches!(
            e,
            Effect::WriteOutput
                | Effect::ModifyInput
                | Effect::ModifyAux
                | Effect::Env
                | Effect::Unknown
        )
    })
}

fn attempt_from_output(
    unit: &ExecutionUnit,
    executor_id: &ExecutorId,
    role: &str,
    status: ExecutionStatus,
    out: &UnitExecutionOutput,
) -> ExecutionAttempt {
    ExecutionAttempt {
        unit_id: unit.id.clone(),
        executor_id: executor_id.clone(),
        role: role.to_string(),
        mode: out.mode,
        status,
        tokens_used: out.tokens_used,
        historical_replayed_tokens: out.historical_replayed_tokens,
        cost_usd: out.cost_usd,
        cost: CostAccounting {
            incurred_usd: out.cost_usd,
            historical_replayed_usd: out.historical_replayed_usd,
            estimated_usd: None,
            unknown_cost: false,
        },
        latency_ms: out.latency_ms,
        cache_hit: out.cache_hit,
        note: out.notes.join("; "),
    }
}

fn attempt_from_error(
    unit: &ExecutionUnit,
    executor_id: &ExecutorId,
    role: &str,
    status: ExecutionStatus,
    msg: &str,
) -> ExecutionAttempt {
    ExecutionAttempt {
        unit_id: unit.id.clone(),
        executor_id: executor_id.clone(),
        role: role.to_string(),
        mode: ExecutionMode::Unconfigured,
        status,
        tokens_used: 0,
        historical_replayed_tokens: 0,
        cost_usd: 0.0,
        cost: CostAccounting {
            incurred_usd: 0.0,
            historical_replayed_usd: 0.0,
            estimated_usd: None,
            unknown_cost: matches!(
                status,
                ExecutionStatus::ExecutorFailed | ExecutionStatus::Timeout
            ),
        },
        latency_ms: 0,
        cache_hit: false,
        note: msg.to_string(),
    }
}

fn aggregate_costs(attempts: &[ExecutionAttempt]) -> CostAccounting {
    let mut incurred = 0.0;
    let mut historical = 0.0;
    let mut unknown = false;
    for a in attempts {
        incurred += a.cost.incurred_usd;
        historical += a.cost.historical_replayed_usd;
        if a.cost.unknown_cost {
            unknown = true;
        }
    }
    CostAccounting {
        incurred_usd: incurred,
        historical_replayed_usd: historical,
        estimated_usd: None,
        unknown_cost: unknown,
    }
}

fn uses_cache_only_directly(
    outcome: &OptimizationOutcome,
    cache_only: &BTreeSet<ExecutorId>,
) -> bool {
    let Decision::Selected(plan) = &outcome.decision else {
        return false;
    };
    plan.strategy.values().any(|s| match s {
        UnitStrategy::Single { executor_id } => cache_only.contains(executor_id),
        UnitStrategy::Cascade {
            primary, fallback, ..
        } => cache_only.contains(primary) || cache_only.contains(fallback),
        UnitStrategy::Cached { .. } => false,
    })
}

fn snapshot_directory(dir: &Path) -> Snapshot {
    let mut snap = Snapshot::new();
    snapshot_directory_recursive(dir, dir, &mut snap);
    snap
}

fn snapshot_directory_recursive(root: &Path, current: &Path, snap: &mut Snapshot) {
    if let Ok(entries) = fs::read_dir(current) {
        for entry in entries.flatten() {
            let path = entry.path();
            if path.is_dir() {
                if let Some(name) = entry.file_name().to_str() {
                    if name == ".git" || name == "__pycache__" || name == ".skillc" {
                        continue;
                    }
                }
                snapshot_directory_recursive(root, &path, snap);
            } else if path.is_file() {
                if let (Ok(rel), Ok(bytes)) = (path.strip_prefix(root), fs::read(&path)) {
                    let key = rel.to_string_lossy().replace('\\', "/");
                    snap.insert(key, sha256::hex(&bytes));
                }
            }
        }
    }
}

fn build_effects_audit(
    policy: &RuntimePolicy,
    manifest: &SkillManifest,
    before: &Snapshot,
    after: &Snapshot,
    outputs: &BTreeMap<UnitId, UnitExecutionOutput>,
) -> EffectsAuditSummary {
    let mut prevented = Vec::new();
    let mut observed = Vec::new();
    let mut unchecked = Vec::new();
    let mut violations = Vec::new();
    let mut all_units_enforced =
        !outputs.is_empty() && policy.isolation >= IsolationCapability::ContainerIsolated;

    for (uid, out) in outputs {
        if let Some(sub) = &out.effects_audit {
            prevented.extend(sub.prevented.iter().cloned());
            observed.extend(sub.observed.iter().map(|o| format!("{uid}:{o}")));
            unchecked.extend(sub.unchecked.iter().cloned());
            violations.extend(sub.violations.iter().cloned());
            if sub.enforcement_level < EffectEnforcement::Enforced {
                all_units_enforced = false;
            }
        } else if !out.cache_hit {
            all_units_enforced = false;
        }
    }

    let mut changed = Vec::new();
    for (k, v) in after {
        if before.get(k) != Some(v) {
            changed.push(k.clone());
        }
    }
    let mut deleted = Vec::new();
    for k in before.keys() {
        if !after.contains_key(k) {
            deleted.push(k.clone());
        }
    }
    observed.push(format!(
        "skill_dir_recursive_snapshot:changed={changed:?},deleted={deleted:?}"
    ));

    let any_write_allowed = manifest.units.iter().any(|u| {
        u.contract.allowed_effects.iter().any(|e| {
            matches!(
                e,
                Effect::WriteOutput | Effect::ModifyInput | Effect::ModifyAux
            )
        })
    });
    if !any_write_allowed && (!changed.is_empty() || !deleted.is_empty()) {
        violations.push(format!(
            "mutaciones no autorizadas en skill_dir: changed={changed:?}, deleted={deleted:?}"
        ));
    }

    // C4.06 §3.2: cumplimiento global conservador (nivel más débil de las unidades ejecutadas)
    let enforcement_level = if all_units_enforced && !prevented.is_empty() {
        EffectEnforcement::Enforced
    } else {
        unchecked.push("host_network_and_process_isolation_not_prevented".to_string());
        EffectEnforcement::ObservedOnly
    };

    EffectsAuditSummary {
        enforcement_level,
        prevented,
        observed,
        unchecked,
        violations,
    }
}

fn hash_external_state(external_state: &BTreeMap<String, String>) -> Result<String, EngineError> {
    let bytes = serde_json::to_vec(external_state)
        .map_err(|e| EngineError::Manifest(ManifestError::Structural(e.to_string())))?;
    Ok(sha256::hex(&bytes))
}

fn build_validity_key_input(
    registered: &RegisteredSkill,
    unit: &ExecutionUnit,
    backing: &ExecutorId,
    request: &SkillRequest,
    policy: &RuntimePolicy,
    allowed_upstream: &BTreeMap<UnitId, String>,
    relevant_external_state: &BTreeMap<String, String>,
) -> Result<ValidityKeyInput, ManifestError> {
    let sem_sha = request.semantic_sha256()?;
    let mex = registered
        .manifest
        .manifest_executor(backing)
        .ok_or_else(|| ManifestError::Structural(format!("backing '{backing}' inexistente")))?;

    let mut upstream_digests = BTreeMap::new();
    for (u, p) in allowed_upstream {
        upstream_digests.insert(u.as_str().to_string(), sha256::hex(p.as_bytes()));
    }

    let mut versions = BTreeMap::from([
        (
            "manifest_sha256".to_string(),
            registered.manifest_sha256.clone(),
        ),
        (
            "executor_version".to_string(),
            mex.executor.profile.version.clone(),
        ),
        (
            "skill_md_sha256".to_string(),
            registered.manifest.skill_md_sha256.clone(),
        ),
    ]);
    if let Some(plan) = &mex.executor.context_plan {
        let plan_bytes =
            serde_json::to_vec(plan).map_err(|e| ManifestError::Structural(e.to_string()))?;
        versions.insert("context_plan_id".to_string(), plan.id.clone());
        versions.insert("context_plan_sha256".to_string(), sha256::hex(&plan_bytes));
    }

    Ok(ValidityKeyInput {
        unit_id: unit.id.clone(),
        executor_id: backing.clone(),
        inputs: BTreeMap::from([("semantic_request_sha256".to_string(), sem_sha)]),
        versions,
        external_state: relevant_external_state.clone(),
        permissions: policy.principal_scope.clone(),
        config: BTreeMap::from([("policy_sha256".to_string(), policy.canonical_sha256()?)]),
        dependencies: upstream_digests,
        domain_contract: BTreeMap::from([(
            "validity_domain".to_string(),
            registered.manifest.validity_domain.clone(),
        )]),
    })
}

const fn adapter_err_to_status(err: &AdapterError) -> ExecutionStatus {
    match err {
        AdapterError::Unavailable(_) => ExecutionStatus::Abstained,
        AdapterError::PolicyDenied(_) | AdapterError::IntegrityFailed(_) => {
            ExecutionStatus::Rejected
        }
        AdapterError::EffectsViolation(_) => ExecutionStatus::EffectsViolation,
        AdapterError::ExecutionFailed(_) => ExecutionStatus::ExecutorFailed,
        AdapterError::Timeout(_) => ExecutionStatus::Timeout,
    }
}

fn dominant_mode(
    outputs: &BTreeMap<UnitId, UnitExecutionOutput>,
    attempts: &[ExecutionAttempt],
) -> ExecutionMode {
    if outputs.values().any(|o| o.mode == ExecutionMode::Simulated)
        || attempts.iter().any(|a| a.mode == ExecutionMode::Simulated)
    {
        return ExecutionMode::Simulated;
    }
    if outputs.values().any(|o| o.mode == ExecutionMode::Real) {
        return ExecutionMode::Real;
    }
    if outputs.values().any(|o| o.mode == ExecutionMode::Replayed) {
        return ExecutionMode::Replayed;
    }
    ExecutionMode::Unconfigured
}

fn now_epoch_secs_fallback(provided: u64) -> u64 {
    if provided > 0 {
        return provided;
    }
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |d| d.as_secs())
}

fn build_non_exec_record(
    registered: &RegisteredSkill,
    status: ExecutionStatus,
    explanation: String,
    binding: Option<&PlanBinding>,
) -> ExecutionRecord {
    let plan_binding = binding.cloned().unwrap_or_else(|| PlanBinding {
        skill_id: registered.manifest.skill_id.clone(),
        manifest_version: registered.manifest.manifest_version.clone(),
        manifest_sha256: registered.manifest_sha256.clone(),
        selected_strategies: BTreeMap::new(),
        executor_fingerprints: BTreeMap::new(),
        constraints_sha256: String::new(),
        policy_sha256: String::new(),
        request_sha256: String::new(),
        external_state_sha256: String::new(),
    });
    ExecutionRecord {
        run_id: unique_run_id(&registered.manifest.skill_id, 0),
        skill_id: registered.manifest.skill_id.clone(),
        status,
        execution_mode: ExecutionMode::Unconfigured,
        strategies: plan_binding.selected_strategies.clone(),
        plan_binding,
        attempts: Vec::new(),
        total_tokens: 0,
        total_cost_usd: 0.0,
        cost: CostAccounting::default(),
        phase_timings_ms: PhaseTimingsMs::default(),
        effects_audit: EffectsAuditSummary::default(),
        latency_ms: 0,
        explanation,
    }
}
