//! Pruebas E2E de la CLI unificada `skillc` (C4.05/C4.06):
//! - Registro e inspección de los 4 manifiestos de ejemplo (C1, C2, C3, C4).
//! - Ciclo completo `plan` → `execute` (miss + hit `X0`) → `explain` → `stats` → `invalidate`.
//! - Procesos independientes del binario compilado `skillc` con códigos de salida semánticos y
//!   demostración de portabilidad **D5** (nueva habilidad `inventory-reorder-check` sin tocar Rust).

use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};

use serde_json::{Value, json};
use skillc::cli::run_cli;

fn args(items: &[&str]) -> Vec<String> {
    items.iter().map(|s| (*s).to_string()).collect()
}

fn run_json(items: &[&str]) -> Value {
    let out = run_cli(&args(items)).unwrap_or_else(|e| panic!("CLI fallo para {items:?}: {e}"));
    serde_json::from_str(&out).expect("salida JSON válida")
}

fn run_bin(argv: &[&str]) -> Output {
    Command::new(env!("CARGO_BIN_EXE_skillc"))
        .args(argv)
        .output()
        .expect("spawn skillc binary")
}

fn write_d5_portability_skill(d5_dir: &Path) -> PathBuf {
    fs::create_dir_all(d5_dir).expect("mkdir d5");
    let skill_md = b"# Inventory Reorder Check (D5)\n\nDetermina si un SKU requiere reposicion.\n";
    let script = b"import json, sys\nctx = json.load(sys.stdin)\nstock = ctx['included_inputs']['stock']\nmin_lvl = ctx['included_inputs']['min_level']\nprint(json.dumps({'ok': True, 'reorder': stock < min_lvl, 'deficit': max(0, min_lvl - stock)}))\n";
    fs::write(d5_dir.join("SKILL.md"), skill_md).expect("write md");
    fs::write(d5_dir.join("reorder.py"), script).expect("write py");
    let md_sha = skillc::compiler::sha256::hex(skill_md);
    let py_sha = skillc::compiler::sha256::hex(script);

    let d5_manifest = json!({
        "manifest_version": "skillc-v1",
        "skill_id": "inventory-reorder-check",
        "origin": "manual",
        "skill_md_sha256": md_sha,
        "validity_domain": "supply-chain-demo",
        "units": [{
            "id": "u_reorder",
            "description": "Evaluar umbral de reposicion",
            "depends_on": [],
            "contract": {
                "allowed_effects": ["READ_TASK"],
                "required_enforcement": "observed_only",
                "min_quality": null,
                "min_coverage": null
            },
            "info_completeness": "verified_complete",
            "info_dependencies": []
        }],
        "executors": [{
            "executor": {
                "id": "x1_reorder_rule",
                "unit_id": "u_reorder",
                "class": "x1_code",
                "description": "Regla determinista de reposicion",
                "output_tags": [],
                "required_upstream_tags": [],
                "profile": {
                    "origin": "measured",
                    "provenance": "d5_portability",
                    "version": "v1",
                    "validity_domain": "supply-chain-demo",
                    "quality": {"kind": "empirical", "successes": 50, "trials": 50},
                    "coverage": {"kind": "empirical", "successes": 50, "trials": 50},
                    "cost": {"build_usd": 0.0, "exec_usd": 0.0, "verify_usd": 0.0001},
                    "latency_p50_ms": 15,
                    "latency_p95_ms": 40,
                    "effects_potential": ["READ_TASK"],
                    "effect_enforcement": "observed_only"
                },
                "context_plan": null
            },
            "adapter": {
                "adapter": "subprocess",
                "command": "python3",
                "args": ["reorder.py"],
                "requires_isolation": false
            },
            "artifacts": [{"path": "reorder.py", "sha256": py_sha}]
        }],
        "cascades": [],
        "reuse_specs": [],
        "requested_verifiers": ["json_ok"],
        "default_constraints": {
            "min_quality": 0.85,
            "min_coverage": 0.85,
            "max_latency_p95_ms": 2000,
            "confidence_z": 1.96
        }
    });
    fs::write(
        d5_dir.join("skillc.manifest.json"),
        serde_json::to_vec_pretty(&d5_manifest).expect("ser d5"),
    )
    .expect("write d5 manifest");
    let req_path = d5_dir.join("req.json");
    fs::write(
        &req_path,
        serde_json::to_vec_pretty(&json!({
            "request_id": "d5-run-1",
            "input_json": {"stock": 12, "min_level": 25},
            "files": {},
            "principal_scope": {"cli_user": "local"},
            "raw_text": null
        }))
        .expect("ser req"),
    )
    .expect("write req");
    req_path
}

#[test]
fn cli_registers_and_inspects_all_four_example_manifests() {
    let root = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    let state_dir =
        std::env::temp_dir().join(format!("skillc_cli_c405_reg_{}", std::process::id()));
    let _ = fs::remove_dir_all(&state_dir);
    let st = state_dir.to_string_lossy().to_string();

    for name in [
        "c1-energy-market",
        "c2-doc-classifier",
        "c3-enterprise-search",
        "c4-integrated-demo",
    ] {
        let dir = root.join("examples/skills").join(name);
        let dir_s = dir.to_string_lossy().to_string();
        let v = run_json(&["register", &dir_s, "--state", &st]);
        assert_eq!(v["registered"], Value::Bool(true));
        assert_eq!(v["skill_id"], Value::String(name.to_string()));
    }

    let insp_all = run_json(&["inspect", "--state", &st]);
    assert_eq!(insp_all["skills"].as_array().map(Vec::len), Some(4));

    let insp_c4 = run_json(&["inspect", "c4-integrated-demo", "--state", &st]);
    assert_eq!(insp_c4["units"].as_array().map(Vec::len), Some(2));

    let _ = fs::remove_dir_all(&state_dir);
}

#[test]
fn cli_runs_full_plan_execute_explain_stats_and_invalidate_lifecycle() {
    let root = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    let state_dir =
        std::env::temp_dir().join(format!("skillc_cli_c405_life_{}", std::process::id()));
    let _ = fs::remove_dir_all(&state_dir);
    let st = state_dir.to_string_lossy().to_string();

    let demo_dir = root.join("examples/skills/c4-integrated-demo");
    let demo_s = demo_dir.to_string_lossy().to_string();
    let req_s = demo_dir.join("request.json").to_string_lossy().to_string();
    let ext_s = demo_dir
        .join("ext_state.json")
        .to_string_lossy()
        .to_string();
    let plan_file = state_dir.join("plan_binding.json");
    let plan_s = plan_file.to_string_lossy().to_string();

    run_json(&["register", &demo_s, "--state", &st]);

    let plan_out = run_json(&[
        "plan",
        "c4-integrated-demo",
        "--request",
        &req_s,
        "--ext",
        &ext_s,
        "--horizon",
        "100",
        "--out-plan",
        &plan_s,
        "--state",
        &st,
        "--allow-host",
    ]);
    assert_eq!(plan_out["decision"], Value::String("selected".to_string()));
    assert!(plan_file.exists());

    let ex1 = run_json(&[
        "execute",
        "c4-integrated-demo",
        "--request",
        &req_s,
        "--ext",
        &ext_s,
        "--plan",
        &plan_s,
        "--state",
        &st,
        "--allow-host",
    ]);
    assert_eq!(ex1["status"], Value::String("completed".to_string()));
    assert_eq!(ex1["execution_mode"], Value::String("real".to_string()));
    assert_eq!(ex1["outputs"]["u_c2"]["cache_hit"], Value::Bool(false));

    let ex2 = run_json(&[
        "execute",
        "c4-integrated-demo",
        "--request",
        &req_s,
        "--ext",
        &ext_s,
        "--state",
        &st,
        "--allow-host",
    ]);
    assert_eq!(ex2["status"], Value::String("completed".to_string()));
    assert_eq!(ex2["outputs"]["u_c2"]["cache_hit"], Value::Bool(true));

    let explain = run_json(&["explain", "--state", &st]);
    assert_eq!(
        explain["skill_id"],
        Value::String("c4-integrated-demo".to_string())
    );
    assert!(explain["effects_audit"]["observed"].is_array());

    let stats = run_json(&["stats", "--skill", "c4-integrated-demo", "--state", &st]);
    assert_eq!(stats["total_runs"], Value::from(2));
    assert_eq!(stats["completed"], Value::from(2));
    assert_eq!(stats["cache_hits"], Value::from(1));

    let inv = run_json(&[
        "invalidate",
        "--skill",
        "c4-integrated-demo",
        "--source",
        "kb",
        "--key",
        "rules",
        "--state",
        &st,
    ]);
    assert_eq!(inv["invalidated_entries"], Value::from(1));

    let _ = fs::remove_dir_all(&state_dir);
}

#[test]
fn cli_binary_independent_processes_exit_codes_and_d5_portability_skill() {
    let root = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    let base = std::env::temp_dir().join(format!("skillc_bin_c406_{}", std::process::id()));
    let state_dir = base.join("state");
    let d5_dir = base.join("inventory-reorder-check");
    let _ = fs::remove_dir_all(&base);
    let st = state_dir.to_string_lossy().to_string();

    // 1. Proceso independiente: código de salida 2 (Rejected sin permiso NETWORK) y 3 (Abstained con NETWORK pero sin backend LLM)
    let c3_dir = root.join("examples/skills/c3-enterprise-search");
    let c3_s = c3_dir.to_string_lossy().to_string();
    assert_eq!(
        run_bin(&["register", &c3_s, "--state", &st]).status.code(),
        Some(0)
    );
    let c3_rejected = run_bin(&["plan", "c3-enterprise-search", "--state", &st]);
    assert_eq!(c3_rejected.status.code(), Some(2));

    let net_policy_path = base.join("policy_net.json");
    fs::create_dir_all(&base).expect("mkdir base");
    fs::write(
        &net_policy_path,
        r#"{"granted_effects":["READ_TASK","WRITE_OUTPUT","NETWORK"],"authorized_verifiers":["json_valid","json_ok","non_empty"],"isolation":"detection_only","allow_unisolated_subprocess":false,"principal_scope":{"cli_user":"local"}}"#,
    )
    .expect("write policy");
    let net_p = net_policy_path.to_string_lossy().to_string();
    let c3_plan = run_bin(&[
        "plan",
        "c3-enterprise-search",
        "--policy",
        &net_p,
        "--state",
        &st,
    ]);
    assert_eq!(c3_plan.status.code(), Some(3));

    // 2. D5 — Nueva habilidad ajena a C1/C2/C3 ejecutada desde procesos independientes del binario
    let req_path = write_d5_portability_skill(&d5_dir);
    let d5_s = d5_dir.to_string_lossy().to_string();
    let req_s = req_path.to_string_lossy().to_string();
    assert_eq!(
        run_bin(&["register", &d5_s, "--state", &st]).status.code(),
        Some(0)
    );
    let exec_out = run_bin(&[
        "execute",
        "inventory-reorder-check",
        "--request",
        &req_s,
        "--state",
        &st,
        "--allow-host",
    ]);
    assert_eq!(exec_out.status.code(), Some(0));
    let parsed: Value = serde_json::from_slice(&exec_out.stdout).expect("json d5");
    assert_eq!(parsed["status"], Value::String("completed".to_string()));
    assert!(
        parsed["outputs"]["u_reorder"]["payload"]
            .as_str()
            .is_some_and(|p| p.contains("\"deficit\": 13") || p.contains("\"deficit\":13"))
    );

    let _ = fs::remove_dir_all(&base);
}
