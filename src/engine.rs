//! Orquestador común del runtime integrado de `skillc` (C4.02).
//!
//! Conecta sin duplicar lógica los motores existentes:
//! - [`crate::manifest`] (`SkillManifest`, `RuntimePolicy`, `PlanBinding`, `SkillRequest`)
//! - [`crate::registry`] (`CapabilityRegistry`)
//! - [`crate::optimizer`] (`optimize`)
//! - [`crate::reuse`] (`ExactCacheStore`, `RuntimeVerifierRegistry`, TOCTOU)
//! - [`crate::state`] (`StateStore`, persistencia atómica y saneamiento de caché)
//! - [`adapters`] (`UnitExecutorAdapter` `X1`–`X5`)

pub mod adapters;

#[cfg(test)]
mod tests;

use std::collections::BTreeMap;
use std::path::Path;
use std::time::{SystemTime, UNIX_EPOCH};

use crate::compiler::sha256;
use crate::manifest::{
    AuthorizedManifestView, ExecutionMode, ExecutionStatus, ManifestError, PlanBinding,
    PlanConstraintsDigestInput, PolicyViolation, RuntimePolicy, SkillManifest, SkillRequest,
};
use crate::optimizer::{
    Decision, OptimizationOutcome, OptimizationProblem, ReuseSpec, UnitStrategy, optimize,
};
use crate::registry::{ExecutionUnit, ExecutorId, UnitId};
use crate::reuse::{
    ContractVerificationReceipt, ExactCacheStore, LookupResult, RuntimeVerifierRegistry,
    SnapshotToken, ValidityKeyInput, VerifiedInsertRequest, canonical_validity_key,
};
use crate::state::{ExecutionRecord, RegisteredSkill, StateError, StateStore};

pub use adapters::{
    AdapterError, AgentX5Adapter, C1IsolatedRunner, LlmAdapter, SkillProgramAdapter,
    SubprocessAdapter, UnitExecutionInput, UnitExecutionOutput, UnitExecutorAdapter,
};

/// Error de nivel de orquestación en [`SkillEngine`].
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EngineError {
    /// La habilidad solicitada no está registrada en el estado local.
    SkillNotRegistered(String),
    /// Error en el manifiesto o integridad de ficheros.
    Manifest(ManifestError),
    /// Error de persistencia en `.skillc/`.
    State(StateError),
    /// La política del runtime bloqueó la planificación (p. ej. verificador no autorizado o unidad sin candidatos).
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
        /// Vista autorizada y filtrada del manifiesto.
        authorized_view: Box<AuthorizedManifestView>,
    },
    /// El optimizador se abstuvo explícitamente (no existe estrategia admisible).
    Abstained {
        /// Informe completo de abstención y rechazos.
        outcome: OptimizationOutcome,
    },
}

struct TopologicalRun {
    status: ExecutionStatus,
    outputs: BTreeMap<UnitId, UnitExecutionOutput>,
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
    /// Registro persistido en `StateStore` (para `explain` y `stats`).
    pub record: ExecutionRecord,
}

/// Orquestador común del runtime de `skillc` (C4.02).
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
    /// `SubprocessAdapter`, `LlmAdapter::new`, `AgentX5Adapter`).
    #[must_use]
    pub fn new(state_store: StateStore, verifiers: RuntimeVerifierRegistry) -> Self {
        Self {
            state_store,
            verifiers,
            adapters: vec![
                Box::new(SkillProgramAdapter::unconfigured()),
                Box::new(SubprocessAdapter),
                Box::new(LlmAdapter::new()),
                Box::new(AgentX5Adapter),
            ],
        }
    }

    /// Reemplaza la lista de adaptadores (útil para inyectar `C1IsolatedRunner` o `LlmAdapter` con replays).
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

    /// Planifica la estrategia óptima admisible para `skill_id` bajo `policy` y `horizon`,
    /// filtrando ejecutores no autorizados sin rechazar la habilidad si quedan alternativas.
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
        let state = self.state_store.load().map_err(EngineError::State)?;
        let registered = state
            .skills
            .get(skill_id)
            .ok_or_else(|| EngineError::SkillNotRegistered(skill_id.to_string()))?;
        plan_registered(registered, request, policy, horizon, external_state)
    }

    /// Ejecuta `skill_id` de extremo a extremo:
    /// 1. Carga y sanea las cachés persistentes frente a `policy` (`load_and_sanitize`).
    /// 2. Re-planifica bajo `policy` y, si se suministró `precomputed_plan`, verifica que no haya
    ///    quedado obsoleto (`PlanBinding::verify_current`).
    /// 3. Ejecuta las unidades en orden topológico (`Single`, `Cascade` o `Cached` `X0` con TOCTOU).
    /// 4. Comprueba los verificadores autorizados del runtime y persiste caché y `ExecutionRecord`.
    ///
    /// # Errors
    /// Devuelve [`EngineError`] solo ante fallos estructurales (habilidad inexistente, fallo de E/S
    /// de estado); los rechazos de plan, abstenciones o fallos de verificación se devuelven en
    /// [`ExecutionResult`] con su [`ExecutionStatus`] explícito.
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
        let (state, _restore_reports) = self
            .state_store
            .load_and_sanitize(policy)
            .map_err(EngineError::State)?;
        let registered = state
            .skills
            .get(skill_id)
            .cloned()
            .ok_or_else(|| EngineError::SkillNotRegistered(skill_id.to_string()))?;

        let planned = plan_registered(&registered, request, policy, horizon, external_state)?;
        let (binding, authorized_view) = match planned {
            PlannedExecution::Abstained { outcome } => {
                let record = build_non_exec_record(
                    &registered,
                    ExecutionStatus::Abstained,
                    format!("optimizador abstuvo: {:?}", outcome.decision),
                    precomputed_plan,
                );
                self.persist_run(record.clone(), None)?;
                return Ok(ExecutionResult {
                    status: ExecutionStatus::Abstained,
                    execution_mode: ExecutionMode::Unconfigured,
                    unit_outputs: BTreeMap::new(),
                    record,
                });
            }
            PlannedExecution::Selected {
                binding,
                authorized_view,
                ..
            } => (binding, authorized_view),
        };

        if let Some(expected_plan) = precomputed_plan {
            if let Err(reason) = expected_plan.verify_current(&binding) {
                let record = build_non_exec_record(
                    &registered,
                    ExecutionStatus::Rejected,
                    format!("plan obsoleto rechazado antes de ejecutar: {reason}"),
                    Some(&binding),
                );
                self.persist_run(record.clone(), None)?;
                return Ok(ExecutionResult {
                    status: ExecutionStatus::Rejected,
                    execution_mode: ExecutionMode::Unconfigured,
                    unit_outputs: BTreeMap::new(),
                    record,
                });
            }
        }

        let mut cache = state
            .caches
            .get(skill_id)
            .cloned()
            .unwrap_or_else(ExactCacheStore::new);
        cache.sanitize_after_restore(&policy.authorized_verifiers);

        let topo_run = self.run_topological_plan(
            &registered,
            &authorized_view,
            &binding,
            request,
            policy,
            external_state,
            now_epoch_secs,
            &mut cache,
        )?;
        let final_status = topo_run.status;
        let unit_outputs = topo_run.outputs;
        let explanation_notes = topo_run.notes;

        let total_tokens: u64 = unit_outputs.values().map(|o| o.tokens_used).sum();
        let total_cost_usd: f64 = unit_outputs.values().map(|o| o.cost_usd).sum();
        let latency_ms: u64 = unit_outputs.values().map(|o| o.latency_ms).sum();
        let execution_mode = dominant_mode(&unit_outputs);

        let record = ExecutionRecord {
            run_id: format!(
                "run-{}-{}",
                skill_id,
                now_epoch_secs_fallback(now_epoch_secs)
            ),
            skill_id: skill_id.to_string(),
            status: final_status,
            execution_mode,
            plan_binding: (*binding).clone(),
            strategies: binding.selected_strategies,
            total_tokens,
            total_cost_usd,
            latency_ms,
            explanation: explanation_notes.join("; "),
        };

        self.persist_run(record.clone(), Some((skill_id.to_string(), cache)))?;

        Ok(ExecutionResult {
            status: final_status,
            execution_mode,
            unit_outputs,
            record,
        })
    }

    #[allow(clippy::too_many_arguments)]
    fn run_topological_plan(
        &self,
        registered: &RegisteredSkill,
        authorized_view: &AuthorizedManifestView,
        binding: &PlanBinding,
        request: &SkillRequest,
        policy: &RuntimePolicy,
        external_state: &BTreeMap<String, String>,
        now_epoch_secs: u64,
        cache: &mut ExactCacheStore,
    ) -> Result<TopologicalRun, EngineError> {
        let topo = authorized_view
            .registry
            .topological_order()
            .map_err(|e| EngineError::Optimizer(e.to_string()))?;

        let mut unit_outputs: BTreeMap<UnitId, UnitExecutionOutput> = BTreeMap::new();
        let mut upstream_payloads: BTreeMap<UnitId, String> = BTreeMap::new();
        let mut final_status = ExecutionStatus::Completed;
        let mut explanation_notes = Vec::new();

        for unit_id in topo {
            let Some(unit) = authorized_view.registry.unit(&unit_id) else {
                continue;
            };
            let Some(strategy) = binding.selected_strategies.get(&unit_id) else {
                final_status = ExecutionStatus::Abstained;
                explanation_notes.push(format!("sin estrategia para unidad '{unit_id}'"));
                break;
            };

            let step_res = self.execute_unit_strategy(
                registered,
                unit,
                strategy,
                request,
                policy,
                &upstream_payloads,
                external_state,
                now_epoch_secs,
                cache,
            );

            match step_res {
                Ok(out) => {
                    explanation_notes.extend(out.notes.iter().cloned());
                    upstream_payloads.insert(unit_id.clone(), out.payload.clone());
                    unit_outputs.insert(unit_id, out);
                }
                Err((status, msg)) => {
                    final_status = status;
                    explanation_notes.push(msg);
                    break;
                }
            }
        }
        Ok(TopologicalRun {
            status: final_status,
            outputs: unit_outputs,
            notes: explanation_notes,
        })
    }

    #[allow(clippy::too_many_arguments)]
    fn execute_unit_strategy(
        &self,
        registered: &RegisteredSkill,
        unit: &ExecutionUnit,
        strategy: &UnitStrategy,
        request: &SkillRequest,
        policy: &RuntimePolicy,
        upstream_payloads: &BTreeMap<UnitId, String>,
        external_state: &BTreeMap<String, String>,
        now_epoch_secs: u64,
        cache: &mut ExactCacheStore,
    ) -> Result<UnitExecutionOutput, (ExecutionStatus, String)> {
        match strategy {
            UnitStrategy::Single { executor_id } => {
                let out = self.run_single_executor(
                    registered,
                    unit,
                    executor_id,
                    request,
                    policy,
                    upstream_payloads,
                    external_state,
                )?;
                self.verify_payload_against_manifest(&registered.manifest, &out.payload)?;
                Ok(out)
            }
            UnitStrategy::Cascade {
                cascade_id,
                primary,
                fallback,
            } => {
                let primary_out = self.run_single_executor(
                    registered,
                    unit,
                    primary,
                    request,
                    policy,
                    upstream_payloads,
                    external_state,
                );
                if let Ok(mut out) = primary_out {
                    if self
                        .verify_payload_against_manifest(&registered.manifest, &out.payload)
                        .is_ok()
                    {
                        out.notes
                            .push(format!("cascade:{cascade_id}:resolved_by_primary"));
                        return Ok(out);
                    }
                }
                let mut fb_out = self.run_single_executor(
                    registered,
                    unit,
                    fallback,
                    request,
                    policy,
                    upstream_payloads,
                    external_state,
                )?;
                self.verify_payload_against_manifest(&registered.manifest, &fb_out.payload)?;
                fb_out
                    .notes
                    .push(format!("cascade:{cascade_id}:escalated_to_fallback"));
                Ok(fb_out)
            }
            UnitStrategy::Cached { cache_id, backing } => self.run_cached_strategy(
                registered,
                unit,
                cache_id,
                backing,
                request,
                policy,
                upstream_payloads,
                external_state,
                now_epoch_secs,
                cache,
            ),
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
        policy: &RuntimePolicy,
        upstream_payloads: &BTreeMap<UnitId, String>,
        external_state: &BTreeMap<String, String>,
        now_epoch_secs: u64,
        cache: &mut ExactCacheStore,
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

        let key_input = build_validity_key_input(
            registered,
            unit,
            backing,
            request,
            policy,
            upstream_payloads,
            external_state,
        )
        .map_err(|e| (ExecutionStatus::Rejected, e.to_string()))?;
        let key_sha = canonical_validity_key(&key_input);

        if let LookupResult::Hit { payload, snapshot } =
            cache.lookup_and_verify(&key_sha, external_state, now_epoch_secs)
        {
            if cache
                .reverify_before_commit(&snapshot, external_state)
                .is_ok()
            {
                return Ok(UnitExecutionOutput {
                    payload,
                    mode: ExecutionMode::Replayed,
                    tokens_used: 0,
                    cost_usd: 0.0,
                    latency_ms: 0,
                    cache_hit: true,
                    notes: vec![format!("x0_cache_hit:{cache_id}")],
                });
            }
        }

        // Cache miss -> ejecutar backing, verificar y almacenar en ExactCacheStore
        let mut out = self.run_single_executor(
            registered,
            unit,
            backing,
            request,
            policy,
            upstream_payloads,
            external_state,
        )?;
        let receipt = self.verify_payload_against_manifest(&registered.manifest, &out.payload)?;

        if let Some(first_receipt) = receipt {
            let snapshot = SnapshotToken {
                captured_at_epoch_secs: now_epoch_secs,
                state_digests: external_state.clone(),
            };
            let tracked_targets = unit
                .info_dependencies
                .iter()
                .map(|d| d.target.clone())
                .collect();
            let _ = cache.insert_verified(VerifiedInsertRequest {
                unit,
                contract: &reuse_spec.validity,
                key_input: &key_input,
                authorized_permissions: &policy.principal_scope,
                verification_receipt: first_receipt,
                payload: out.payload.clone(),
                snapshot,
                created_at_epoch_secs: now_epoch_secs,
                tracked_targets,
            });
            out.notes.push(format!("x0_cache_miss_stored:{cache_id}"));
        }
        Ok(out)
    }

    #[allow(clippy::too_many_arguments)]
    fn run_single_executor(
        &self,
        registered: &RegisteredSkill,
        unit: &ExecutionUnit,
        executor_id: &ExecutorId,
        request: &SkillRequest,
        policy: &RuntimePolicy,
        upstream_payloads: &BTreeMap<UnitId, String>,
        external_state: &BTreeMap<String, String>,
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

        let input = UnitExecutionInput {
            skill_dir: &registered.source_dir,
            unit,
            manifest_executor: mex,
            request,
            upstream_outputs: upstream_payloads,
            policy,
            external_state,
        };

        adapter
            .execute(&input)
            .map_err(|err| (adapter_err_to_status(&err), err.to_string()))
    }

    fn verify_payload_against_manifest(
        &self,
        manifest: &SkillManifest,
        payload: &str,
    ) -> Result<Option<ContractVerificationReceipt>, (ExecutionStatus, String)> {
        let mut first_receipt = None;
        for vid in &manifest.requested_verifiers {
            let receipt = self.verifiers.verify(vid, payload).map_err(|reason| {
                (
                    ExecutionStatus::VerificationFailed,
                    format!("verificador '{vid}' rechazó salida: {reason}"),
                )
            })?;
            if first_receipt.is_none() {
                first_receipt = Some(receipt);
            }
        }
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

fn plan_registered(
    registered: &RegisteredSkill,
    request: &SkillRequest,
    policy: &RuntimePolicy,
    horizon: u64,
    external_state: &BTreeMap<String, String>,
) -> Result<PlannedExecution, EngineError> {
    let manifest = &registered.manifest;
    let authorized_view = policy
        .authorize_and_filter(manifest)
        .map_err(EngineError::PolicyBlocked)?;

    let units: Vec<UnitId> = manifest.units.iter().map(|u| u.id.clone()).collect();
    let problem = OptimizationProblem {
        units,
        horizon: horizon.max(1),
        min_quality: manifest.default_constraints.min_quality,
        min_coverage: manifest.default_constraints.min_coverage,
        max_latency_p95_ms: manifest.default_constraints.max_latency_p95_ms,
        confidence_z: manifest.default_constraints.confidence_z,
        required_validity_domain: Some(manifest.validity_domain.clone()),
        cascades: authorized_view.admissible_cascades.clone(),
        reuse_specs: authorized_view.admissible_reuse_specs.clone(),
        interactions: Vec::new(),
    };

    let outcome = optimize(&authorized_view.registry, &problem)
        .map_err(|e| EngineError::Optimizer(e.to_string()))?;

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
            let ext_sha = hash_external_state(external_state)?;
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
                authorized_view: Box::new(authorized_view),
            })
        }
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
    upstream_payloads: &BTreeMap<UnitId, String>,
    external_state: &BTreeMap<String, String>,
) -> Result<ValidityKeyInput, ManifestError> {
    let req_sha = request.canonical_sha256()?;
    let mex = registered
        .manifest
        .manifest_executor(backing)
        .ok_or_else(|| ManifestError::Structural(format!("backing '{backing}' inexistente")))?;

    let mut upstream_digests = BTreeMap::new();
    for (u, p) in upstream_payloads {
        upstream_digests.insert(u.as_str().to_string(), sha256::hex(p.as_bytes()));
    }

    Ok(ValidityKeyInput {
        unit_id: unit.id.clone(),
        executor_id: backing.clone(),
        inputs: BTreeMap::from([("request_sha256".to_string(), req_sha)]),
        versions: BTreeMap::from([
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
        ]),
        external_state: external_state.clone(),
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
        AdapterError::ExecutionFailed(_) => ExecutionStatus::ExecutorFailed,
        AdapterError::Timeout(_) => ExecutionStatus::Timeout,
    }
}

fn dominant_mode(outputs: &BTreeMap<UnitId, UnitExecutionOutput>) -> ExecutionMode {
    if outputs.is_empty() {
        return ExecutionMode::Unconfigured;
    }
    if outputs.values().any(|o| o.mode == ExecutionMode::Simulated) {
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
        run_id: format!(
            "run-{}-{}",
            registered.manifest.skill_id,
            now_epoch_secs_fallback(0)
        ),
        skill_id: registered.manifest.skill_id.clone(),
        status,
        execution_mode: ExecutionMode::Unconfigured,
        strategies: plan_binding.selected_strategies.clone(),
        plan_binding,
        total_tokens: 0,
        total_cost_usd: 0.0,
        latency_ms: 0,
        explanation,
    }
}
