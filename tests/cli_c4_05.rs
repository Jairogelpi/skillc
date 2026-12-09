//! Pruebas E2E de la CLI unificada `skillc` (C4.05) sobre los 4 manifiestos de ejemplo
//! (`c1-energy-market`, `c2-doc-classifier`, `c3-enterprise-search`, `c4-integrated-demo`).

use std::fs;
use std::path::PathBuf;

use serde_json::Value;
use skillc::cli::run_cli;

fn args(items: &[&str]) -> Vec<String> {
    items.iter().map(|s| (*s).to_string()).collect()
}

fn run_json(items: &[&str]) -> Value {
    let out = run_cli(&args(items)).unwrap_or_else(|e| panic!("CLI fallo para {items:?}: {e}"));
    serde_json::from_str(&out).expect("salida JSON válida")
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
