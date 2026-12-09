//! Contrato de validez exacta (`ValidityContract`), clave canónica SHA-256 y guardas TOCTOU (C3.01.2).

use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};

use crate::compiler::sha256;
use crate::registry::{Effect, EffectEnforcement, ExecutionUnit, ExecutorId, UnitId};

use super::types::{ContextClass, DependencyCompleteness, DependencyTarget, Observability};

/// Política de red para unidades con [`Effect::Network`].
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum NetworkReusePolicy {
    /// Prohíbe reutilizar unidades con efecto [`Effect::Network`].
    #[default]
    Forbidden,
    /// Autoriza reutilizar decisiones neuronales puras sobre instantáneas versionadas.
    PureSnapshotInference,
}

/// Contrato exigible para reutilizar resultados exactos (`X0`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ValidityContract {
    /// Identificadores de dependencias que deben entrar en la clave canónica.
    pub key_deps: Vec<String>,
    /// Exige incluir huellas de versión de ejecutor, código, prompt, esquema y `SKILL.md`.
    pub requires_version_digest: bool,
    /// Exige incluir huella de permisos y ámbito de acceso (`principal_scope`).
    pub requires_permission_digest: bool,
    /// Exige incluir huella de configuración y umbrales activos.
    pub requires_config_digest: bool,
    /// Vigencia temporal máxima opcional (segundos) para estado dependiente del tiempo.
    pub max_age_secs: Option<u64>,
    /// Política respecto a [`Effect::Network`] en decisiones neuronales puras.
    #[serde(default)]
    pub network_policy: NetworkReusePolicy,
    /// Nivel de cumplimiento garantizado de las comprobaciones de validez.
    pub enforcement: EffectEnforcement,
}

/// Entrada canónica de siete dimensiones para calcular la clave exacta SHA-256.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ValidityKeyInput {
    /// Unidad de ejecución.
    pub unit_id: UnitId,
    /// Ejecutor que produjo o respalda el resultado.
    pub executor_id: ExecutorId,
    /// 1. Huellas de entradas (`Mandatory` y `Optional` incluidas o `omitted`).
    pub inputs: BTreeMap<String, String>,
    /// 2. Versiones (`executor_version`, `model_id`, `context_plan_version`, `skill_md_sha256`).
    pub versions: BTreeMap<String, String>,
    /// 3. Huellas verificadas de estado externo.
    pub external_state: BTreeMap<String, String>,
    /// 4. Huellas de permisos y ámbito de acceso (`allowed_effects`, `principal_scope`).
    pub permissions: BTreeMap<String, String>,
    /// 5. Huellas de configuración y umbrales.
    pub config: BTreeMap<String, String>,
    /// 6. Huellas de dependencias aguas arriba y búsquedas negativas/conjuntos.
    pub dependencies: BTreeMap<String, String>,
    /// 7. Dominio de validez y contrato de ejecución.
    pub domain_contract: BTreeMap<String, String>,
}

fn push_len_prefixed(buf: &mut Vec<u8>, s: &str) {
    let bytes = s.as_bytes();
    buf.extend_from_slice(&(bytes.len() as u64).to_le_bytes());
    buf.extend_from_slice(bytes);
}

fn push_map(buf: &mut Vec<u8>, label: &str, map: &BTreeMap<String, String>) {
    push_len_prefixed(buf, label);
    buf.extend_from_slice(&(map.len() as u64).to_le_bytes());
    for (k, v) in map {
        push_len_prefixed(buf, k);
        push_len_prefixed(buf, v);
    }
}

/// Calcula el resumen `SHA-256` canónico de las siete dimensiones con prefijos de longitud.
#[must_use]
pub fn canonical_validity_key(input: &ValidityKeyInput) -> String {
    let mut buf = Vec::new();
    push_len_prefixed(&mut buf, "skillc-validity-v1");
    push_len_prefixed(&mut buf, input.unit_id.as_str());
    push_len_prefixed(&mut buf, input.executor_id.as_str());
    push_map(&mut buf, "inputs", &input.inputs);
    push_map(&mut buf, "versions", &input.versions);
    push_map(&mut buf, "external_state", &input.external_state);
    push_map(&mut buf, "permissions", &input.permissions);
    push_map(&mut buf, "config", &input.config);
    push_map(&mut buf, "dependencies", &input.dependencies);
    push_map(&mut buf, "domain_contract", &input.domain_contract);
    sha256::hex(&buf)
}

/// Instantánea inmutable de huellas verificadas para prevenir condiciones TOCTOU.
///
/// Corrección C3.00 §3.3 y C3.01 §3.3: entre la comprobación de caché (*Time of Check*) y la
/// aplicación de efectos (*Time of Use*), `reverify_before_commit` verifica que estas huellas
/// siguen vigentes. En C3 se opera sobre instantáneas inmutables del corpus; en sistemas con
/// mutaciones concurrentes esta guarda no sustituye a transacciones o escrituras condicionadas a versión.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SnapshotToken {
    /// Instante de captura (segundos desde época Unix).
    pub captured_at_epoch_secs: u64,
    /// Mapa determinista de `dep_id` → huella/versión observada en el momento de captura.
    pub state_digests: BTreeMap<String, String>,
}

/// Motivo estructural por el que una unidad no puede usar reutilización exacta (`X0`).
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ReuseRejection {
    /// La completitud de dependencias no está justificada (`Unknown` o `EmpiricallyEstimated`).
    IncompleteDependencyProof(DependencyCompleteness),
    /// La unidad tiene efectos de mutación o indeterminados no separados.
    UncacheableSideEffects(Vec<Effect>),
    /// Una dependencia es `Unknown`, `Unobservable` u `Opaque`.
    UncacheableDependency {
        /// Identificador de la dependencia.
        dep_id: String,
        /// Motivo concreto.
        reason: String,
    },
    /// El contrato de validez no alcanza el cumplimiento exigido ni incluye dimensiones críticas.
    InsufficientContract(String),
}

/// Comprueba de forma conservadora si una unidad y su [`ValidityContract`] admiten reutilización `X0`.
///
/// # Errors
/// Devuelve la lista completa de motivos de rechazo si alguna condición de seguridad falla.
pub fn can_safely_reuse(
    unit: &ExecutionUnit,
    contract: &ValidityContract,
) -> Result<(), Vec<ReuseRejection>> {
    let mut errors = Vec::new();

    if unit.info_completeness != DependencyCompleteness::VerifiedComplete {
        errors.push(ReuseRejection::IncompleteDependencyProof(
            unit.info_completeness,
        ));
    }

    let mutating: Vec<Effect> = unit
        .contract
        .allowed_effects
        .iter()
        .copied()
        .filter(|e| match e {
            Effect::ReadTask | Effect::ReadOutput => false,
            Effect::Network => contract.network_policy != NetworkReusePolicy::PureSnapshotInference,
            Effect::WriteOutput
            | Effect::ModifyInput
            | Effect::ModifyAux
            | Effect::Env
            | Effect::HarnessState
            | Effect::Unknown => true,
        })
        .collect();
    if !mutating.is_empty() {
        errors.push(ReuseRejection::UncacheableSideEffects(mutating));
    }

    for dep in &unit.info_dependencies {
        if dep.class == ContextClass::Unknown {
            errors.push(ReuseRejection::UncacheableDependency {
                dep_id: dep.dep_id.clone(),
                reason: "dependencia con clase Unknown".to_string(),
            });
        }
        if dep.class != ContextClass::Redundant {
            if dep.observability == Observability::Unobservable {
                errors.push(ReuseRejection::UncacheableDependency {
                    dep_id: dep.dep_id.clone(),
                    reason: "dependencia no observable (Unobservable)".to_string(),
                });
            }
            if matches!(dep.target, DependencyTarget::Opaque) {
                errors.push(ReuseRejection::UncacheableDependency {
                    dep_id: dep.dep_id.clone(),
                    reason: "dependencia opaca (Opaque)".to_string(),
                });
            }
            if !contract.key_deps.contains(&dep.dep_id) {
                errors.push(ReuseRejection::InsufficientContract(format!(
                    "la dependencia no redundante '{}' falta en key_deps",
                    dep.dep_id
                )));
            }
        }
    }

    if !contract.requires_version_digest
        || !contract.requires_permission_digest
        || !contract.requires_config_digest
    {
        errors.push(ReuseRejection::InsufficientContract(
            "el contrato debe exigir huellas de versión, permisos y configuración".to_string(),
        ));
    }

    if contract.enforcement < unit.contract.required_enforcement {
        errors.push(ReuseRejection::InsufficientContract(format!(
            "cumplimiento {:?} inferior al exigido {:?}",
            contract.enforcement, unit.contract.required_enforcement
        )));
    }

    if errors.is_empty() {
        Ok(())
    } else {
        Err(errors)
    }
}
