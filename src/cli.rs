//! Interfaz de línea de comandos unificada de `skillc` (C4.05).
//!
//! Subcomandos soportados:
//! - `skillc register <skill_dir> [--state <dir>]`
//! - `skillc inspect [skill_id] [--state <dir>]`
//! - `skillc plan <skill_id> [--request <file>] [--policy <file>] [--horizon <n>] [--ext <file>] [--out-plan <file>] [--state <dir>] [--allow-host]`
//! - `skillc execute <skill_id> [--request <file>] [--policy <file>] [--horizon <n>] [--ext <file>] [--plan <file>] [--state <dir>] [--allow-host]`
//! - `skillc explain [run_id] [--state <dir>]`
//! - `skillc stats [--skill <skill_id>] [--state <dir>]`
//! - `skillc invalidate [--skill <skill_id>] (--source <src> [--key <k>] | --unit <unit_id>) [--state <dir>]`
//!
//! Delega **exclusivamente** en [`SkillEngine`] y los módulos existentes, sin duplicar lógica de
//! optimización, contexto, caché ni verificación.

use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

use serde_json::json;

use crate::engine::{
    AgentX5Adapter, DockerC1RuntimeRunner, LlmAdapter, LocalC1ProgramRunner, PlannedExecution,
    SkillEngine, SkillProgramAdapter, SubprocessAdapter, UnitExecutorAdapter,
};
use crate::manifest::{IsolationCapability, PlanBinding, RuntimePolicy, SkillRequest};
use crate::registry::{Effect, UnitId};
use crate::reuse::{ChangeEvent, RuntimeVerifierRegistry};
use crate::state::StateStore;

const USAGE: &str = "\
skillc — compilador y optimizador universal de habilidades (C4.05)

Uso:
  skillc register <skill_dir> [--state <dir>]
  skillc inspect [skill_id] [--state <dir>]
  skillc plan <skill_id> [--request <json>] [--policy <json>] [--horizon <n>] [--ext <json>] [--out-plan <json>] [--state <dir>] [--allow-host]
  skillc execute <skill_id> [--request <json>] [--policy <json>] [--horizon <n>] [--ext <json>] [--plan <json>] [--state <dir>] [--allow-host] [--c1-run-bin <bin>] [--c1-artifact <dir>]
  skillc explain [run_id] [--state <dir>]
  skillc stats [--skill <skill_id>] [--state <dir>]
  skillc invalidate [--skill <skill_id>] (--source <src> [--key <k>] | --unit <unit_id>) [--state <dir>]";

/// Ejecuta la CLI con los argumentos recibidos (sin incluir `argv[0]`) y devuelve el texto de salida.
///
/// # Errors
/// Devuelve un mensaje legible si faltan argumentos o falla alguna operación del motor.
pub fn run_cli(args: &[String]) -> Result<String, String> {
    let Some(cmd) = args.first().map(String::as_str) else {
        return Ok(USAGE.to_string());
    };
    let rest = &args[1..];
    match cmd {
        "-h" | "--help" | "help" => Ok(USAGE.to_string()),
        "register" => cmd_register(rest),
        "inspect" => cmd_inspect(rest),
        "plan" => cmd_plan(rest),
        "execute" => cmd_execute(rest),
        "explain" => cmd_explain(rest),
        "stats" => cmd_stats(rest),
        "invalidate" => cmd_invalidate(rest),
        other => Err(format!("subcomando desconocido: '{other}'\n\n{USAGE}")),
    }
}

fn default_verifiers() -> RuntimeVerifierRegistry {
    let mut reg = RuntimeVerifierRegistry::default();
    let _ = reg.register("json_valid", |p| {
        serde_json::from_str::<serde_json::Value>(p)
            .map(|_| ())
            .map_err(|e| format!("JSON inválido: {e}"))
    });
    let _ = reg.register("json_ok", |p| {
        let v: serde_json::Value =
            serde_json::from_str(p).map_err(|e| format!("JSON inválido: {e}"))?;
        if v.get("ok").and_then(serde_json::Value::as_bool) == Some(true) {
            Ok(())
        } else {
            Err("se esperaba {\"ok\": true}".to_string())
        }
    });
    let _ = reg.register("non_empty", |p| {
        if p.trim().is_empty() {
            Err("salida vacía".to_string())
        } else {
            Ok(())
        }
    });
    reg
}

fn default_policy(allow_host: bool) -> RuntimePolicy {
    RuntimePolicy {
        granted_effects: BTreeSet::from([Effect::ReadTask, Effect::WriteOutput]),
        authorized_verifiers: BTreeSet::from([
            "json_valid".to_string(),
            "json_ok".to_string(),
            "non_empty".to_string(),
        ]),
        isolation: IsolationCapability::DetectionOnly,
        allow_unisolated_subprocess: allow_host,
        principal_scope: BTreeMap::from([("cli_user".to_string(), "local".to_string())]),
    }
}

fn build_engine(
    state_dir: &Path,
    allow_host: bool,
    c1_run_bin: Option<PathBuf>,
    c1_artifact: Option<PathBuf>,
) -> SkillEngine {
    let c1_adapter = match (c1_run_bin, c1_artifact) {
        (Some(bin), Some(art)) => {
            SkillProgramAdapter::with_runner(Box::new(DockerC1RuntimeRunner {
                skillc_run_bin: bin,
                artifact_dir: art,
                expect_manifest_sha256: None,
                timeout_secs: 120,
            }))
        }
        _ if allow_host => {
            SkillProgramAdapter::with_runner(Box::new(LocalC1ProgramRunner::default()))
        }
        _ => SkillProgramAdapter::unconfigured(),
    };

    let adapters: Vec<Box<dyn UnitExecutorAdapter>> = vec![
        Box::new(c1_adapter),
        Box::new(SubprocessAdapter::new()),
        Box::new(LlmAdapter::new()),
        Box::new(AgentX5Adapter),
    ];
    SkillEngine::with_adapters(StateStore::new(state_dir), default_verifiers(), adapters)
}

fn parse_flag_value(args: &[String], flag: &str) -> Result<Option<String>, String> {
    let mut i = 0;
    while i < args.len() {
        if args[i] == flag {
            let val = args
                .get(i + 1)
                .ok_or_else(|| format!("falta valor para {flag}"))?;
            return Ok(Some(val.clone()));
        }
        i += 1;
    }
    Ok(None)
}

fn has_flag(args: &[String], flag: &str) -> bool {
    args.iter().any(|a| a == flag)
}

fn state_dir_from(args: &[String]) -> Result<PathBuf, String> {
    Ok(parse_flag_value(args, "--state")?.map_or_else(|| PathBuf::from(".skillc"), PathBuf::from))
}

fn first_positional(args: &[String]) -> Option<&str> {
    let mut i = 0;
    while i < args.len() {
        let a = &args[i];
        if a.starts_with("--") {
            if a != "--allow-host" {
                i += 2;
                continue;
            }
            i += 1;
            continue;
        }
        return Some(a.as_str());
    }
    None
}

fn load_request(args: &[String]) -> Result<SkillRequest, String> {
    if let Some(path) = parse_flag_value(args, "--request")? {
        let raw = fs::read_to_string(&path).map_err(|e| format!("{path}: {e}"))?;
        return serde_json::from_str(&raw).map_err(|e| format!("request JSON inválido: {e}"));
    }
    Ok(SkillRequest {
        request_id: format!("cli-{}", now_secs()),
        input_json: json!({}),
        files: BTreeMap::new(),
        principal_scope: BTreeMap::from([("cli_user".to_string(), "local".to_string())]),
        raw_text: None,
    })
}

fn load_policy(args: &[String], allow_host: bool) -> Result<RuntimePolicy, String> {
    if let Some(path) = parse_flag_value(args, "--policy")? {
        let raw = fs::read_to_string(&path).map_err(|e| format!("{path}: {e}"))?;
        return serde_json::from_str(&raw).map_err(|e| format!("policy JSON inválido: {e}"));
    }
    Ok(default_policy(allow_host))
}

fn load_ext_state(args: &[String]) -> Result<BTreeMap<String, String>, String> {
    if let Some(path) = parse_flag_value(args, "--ext")? {
        let raw = fs::read_to_string(&path).map_err(|e| format!("{path}: {e}"))?;
        return serde_json::from_str(&raw).map_err(|e| format!("ext JSON inválido: {e}"));
    }
    Ok(BTreeMap::new())
}

fn now_secs() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |d| d.as_secs())
}

fn cmd_register(args: &[String]) -> Result<String, String> {
    let dir = first_positional(args)
        .ok_or_else(|| "uso: skillc register <skill_dir> [--state <dir>]".to_string())?;
    let state_dir = state_dir_from(args)?;
    let engine = build_engine(&state_dir, false, None, None);
    let reg = engine
        .register_skill(Path::new(dir))
        .map_err(|e| format!("error al registrar '{dir}': {e}"))?;
    let summary = json!({
        "registered": true,
        "skill_id": reg.manifest.skill_id,
        "manifest_version": reg.manifest.manifest_version,
        "manifest_sha256": reg.manifest_sha256,
        "units": reg.manifest.units.len(),
        "executors": reg.manifest.executors.len(),
        "reuse_specs": reg.manifest.reuse_specs.len(),
    });
    serde_json::to_string_pretty(&summary).map_err(|e| e.to_string())
}

fn cmd_inspect(args: &[String]) -> Result<String, String> {
    let state_dir = state_dir_from(args)?;
    let store = StateStore::new(&state_dir);
    let state = store.load().map_err(|e| e.to_string())?;

    if let Some(skill_id) = first_positional(args) {
        let reg = state
            .skills
            .get(skill_id)
            .ok_or_else(|| format!("habilidad no registrada: '{skill_id}'"))?;
        let cache_entries = state
            .caches
            .get(skill_id)
            .map_or(0, crate::reuse::ExactCacheStore::len);
        let out = json!({
            "skill_id": reg.manifest.skill_id,
            "source_dir": reg.source_dir,
            "origin": reg.manifest.origin,
            "validity_domain": reg.manifest.validity_domain,
            "manifest_sha256": reg.manifest_sha256,
            "units": reg.manifest.units.iter().map(|u| u.id.as_str()).collect::<Vec<_>>(),
            "executors": reg.manifest.executors.iter().map(|m| json!({
                "id": m.executor.id.as_str(),
                "unit_id": m.executor.unit_id.as_str(),
                "class": m.executor.class,
                "adapter": m.adapter.kind_name(),
            })).collect::<Vec<_>>(),
            "cached_entries": cache_entries,
        });
        return serde_json::to_string_pretty(&out).map_err(|e| e.to_string());
    }

    let list: Vec<_> = state
        .skills
        .values()
        .map(|r| {
            json!({
                "skill_id": r.manifest.skill_id,
                "units": r.manifest.units.len(),
                "executors": r.manifest.executors.len(),
                "source_dir": r.source_dir,
            })
        })
        .collect();
    serde_json::to_string_pretty(&json!({
        "schema_version": state.schema_version,
        "revision": state.revision,
        "skills": list,
        "runs": state.runs.len(),
    }))
    .map_err(|e| e.to_string())
}

fn cmd_plan(args: &[String]) -> Result<String, String> {
    let skill_id = first_positional(args)
        .ok_or_else(|| "uso: skillc plan <skill_id> [opciones]".to_string())?;
    let state_dir = state_dir_from(args)?;
    let allow_host = has_flag(args, "--allow-host");
    let horizon: u64 = parse_flag_value(args, "--horizon")?
        .map(|s| s.parse::<u64>().map_err(|_| "--horizon debe ser entero"))
        .transpose()?
        .unwrap_or(100);
    let request = load_request(args)?;
    let policy = load_policy(args, allow_host)?;
    let ext = load_ext_state(args)?;

    let engine = build_engine(&state_dir, allow_host, None, None);
    let planned = engine
        .plan(skill_id, &request, &policy, horizon, &ext)
        .map_err(|e| e.to_string())?;

    match planned {
        PlannedExecution::Selected {
            binding, outcome, ..
        } => {
            if let Some(out_path) = parse_flag_value(args, "--out-plan")? {
                let bytes = serde_json::to_vec_pretty(&binding).map_err(|e| e.to_string())?;
                fs::write(&out_path, bytes).map_err(|e| format!("{out_path}: {e}"))?;
            }
            serde_json::to_string_pretty(&json!({
                "decision": "selected",
                "binding": binding,
                "outcome": outcome,
            }))
            .map_err(|e| e.to_string())
        }
        PlannedExecution::Abstained { outcome } => serde_json::to_string_pretty(&json!({
            "decision": "abstained",
            "outcome": outcome,
        }))
        .map_err(|e| e.to_string()),
    }
}

fn cmd_execute(args: &[String]) -> Result<String, String> {
    let skill_id = first_positional(args)
        .ok_or_else(|| "uso: skillc execute <skill_id> [opciones]".to_string())?;
    let state_dir = state_dir_from(args)?;
    let allow_host = has_flag(args, "--allow-host");
    let horizon: u64 = parse_flag_value(args, "--horizon")?
        .map(|s| s.parse::<u64>().map_err(|_| "--horizon debe ser entero"))
        .transpose()?
        .unwrap_or(100);
    let request = load_request(args)?;
    let policy = load_policy(args, allow_host)?;
    let ext = load_ext_state(args)?;
    let precomputed: Option<PlanBinding> = match parse_flag_value(args, "--plan")? {
        Some(p) => {
            let raw = fs::read_to_string(&p).map_err(|e| format!("{p}: {e}"))?;
            Some(serde_json::from_str(&raw).map_err(|e| format!("plan JSON inválido: {e}"))?)
        }
        None => None,
    };
    let c1_bin = parse_flag_value(args, "--c1-run-bin")?.map(PathBuf::from);
    let c1_art = parse_flag_value(args, "--c1-artifact")?.map(PathBuf::from);

    let engine = build_engine(&state_dir, allow_host, c1_bin, c1_art);
    let res = engine
        .execute(
            skill_id,
            &request,
            &policy,
            horizon,
            &ext,
            now_secs(),
            precomputed.as_ref(),
        )
        .map_err(|e| e.to_string())?;

    let outputs: BTreeMap<String, serde_json::Value> = res
        .unit_outputs
        .iter()
        .map(|(u, o)| {
            (
                u.as_str().to_string(),
                json!({
                    "payload": o.payload,
                    "mode": o.mode,
                    "cache_hit": o.cache_hit,
                    "latency_ms": o.latency_ms,
                }),
            )
        })
        .collect();

    serde_json::to_string_pretty(&json!({
        "run_id": res.record.run_id,
        "status": res.status,
        "execution_mode": res.execution_mode,
        "outputs": outputs,
        "cost": res.record.cost,
        "phase_timings_ms": res.record.phase_timings_ms,
        "effects_audit": res.record.effects_audit,
        "explanation": res.record.explanation,
    }))
    .map_err(|e| e.to_string())
}

fn cmd_explain(args: &[String]) -> Result<String, String> {
    let state_dir = state_dir_from(args)?;
    let state = StateStore::new(&state_dir)
        .load()
        .map_err(|e| e.to_string())?;
    let target = if let Some(run_id) = first_positional(args) {
        state
            .runs
            .iter()
            .find(|r| r.run_id == run_id)
            .ok_or_else(|| format!("run_id no encontrado: '{run_id}'"))?
    } else {
        state
            .runs
            .last()
            .ok_or_else(|| "no hay ejecuciones registradas todavía".to_string())?
    };
    serde_json::to_string_pretty(target).map_err(|e| e.to_string())
}

fn cmd_stats(args: &[String]) -> Result<String, String> {
    let state_dir = state_dir_from(args)?;
    let filter_skill = parse_flag_value(args, "--skill")?;
    let state = StateStore::new(&state_dir)
        .load()
        .map_err(|e| e.to_string())?;

    let mut total_runs = 0usize;
    let mut completed = 0usize;
    let mut abstained = 0usize;
    let mut cache_hits = 0usize;
    let mut incurred_usd = 0.0;
    let mut historical_usd = 0.0;
    let mut total_latency_ms = 0u64;

    for run in &state.runs {
        if let Some(ref sid) = filter_skill {
            if &run.skill_id != sid {
                continue;
            }
        }
        total_runs += 1;
        match run.status {
            crate::manifest::ExecutionStatus::Completed => completed += 1,
            crate::manifest::ExecutionStatus::Abstained => abstained += 1,
            _ => {}
        }
        cache_hits += run.attempts.iter().filter(|a| a.cache_hit).count();
        incurred_usd += run.cost.incurred_usd;
        historical_usd += run.cost.historical_replayed_usd;
        total_latency_ms = total_latency_ms.saturating_add(run.latency_ms);
    }

    serde_json::to_string_pretty(&json!({
        "registered_skills": state.skills.len(),
        "total_runs": total_runs,
        "completed": completed,
        "abstained": abstained,
        "cache_hits": cache_hits,
        "incurred_usd": incurred_usd,
        "historical_replayed_usd": historical_usd,
        "total_latency_ms": total_latency_ms,
    }))
    .map_err(|e| e.to_string())
}

fn cmd_invalidate(args: &[String]) -> Result<String, String> {
    let state_dir = state_dir_from(args)?;
    let skill_id = parse_flag_value(args, "--skill")?;
    let event = if let Some(unit_str) = parse_flag_value(args, "--unit")? {
        let unit_id = UnitId::new(unit_str).map_err(|e| e.to_string())?;
        ChangeEvent::VersionChanged { unit_id }
    } else if let Some(source) = parse_flag_value(args, "--source")? {
        if let Some(key) = parse_flag_value(args, "--key")? {
            ChangeEvent::RecordUpdated {
                source,
                key,
                field: None,
            }
        } else {
            ChangeEvent::SourceStructureChanged { source }
        }
    } else {
        return Err(
            "especifica --source <src> [--key <k>] o --unit <unit_id> para invalidar".to_string(),
        );
    };

    let engine = build_engine(&state_dir, false, None, None);
    let invalidated = engine
        .invalidate_cache(skill_id.as_deref(), &event)
        .map_err(|e| e.to_string())?;

    serde_json::to_string_pretty(&json!({
        "invalidated_entries": invalidated,
        "event": format!("{event:?}"),
    }))
    .map_err(|e| e.to_string())
}
