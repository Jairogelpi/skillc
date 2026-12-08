//! CLI genérico del optimizador de estrategias de `skillc` (C2.02.05.04).
//!
//! Lee un JSON `{ "registry": CapabilityRegistry, "problem": OptimizationProblem }` y escribe
//! el `OptimizationOutcome` en JSON por stdout (o en el fichero de salida indicado).
//! Completamente independiente del dominio.

use std::env;
use std::fs;
use std::process::ExitCode;

use serde::Deserialize;
use skillc::optimizer::{OptimizationProblem, optimize};
use skillc::registry::CapabilityRegistry;

#[derive(Deserialize)]
struct InputBundle {
    registry: CapabilityRegistry,
    problem: OptimizationProblem,
}

fn run() -> Result<String, String> {
    let args: Vec<String> = env::args().collect();
    if args.len() < 2 || args.len() > 3 {
        return Err("uso: skillc-optimize <input.json> [output.json]".to_string());
    }
    let raw =
        fs::read_to_string(&args[1]).map_err(|e| format!("no se pudo leer {}: {e}", args[1]))?;
    let bundle: InputBundle =
        serde_json::from_str(&raw).map_err(|e| format!("JSON inválido en {}: {e}", args[1]))?;
    let outcome = optimize(&bundle.registry, &bundle.problem).map_err(|e| e.to_string())?;
    let out_json = serde_json::to_string_pretty(&outcome)
        .map_err(|e| format!("error serializando resultado: {e}"))?;
    if let Some(out_path) = args.get(2) {
        fs::write(out_path, format!("{out_json}\n"))
            .map_err(|e| format!("no se pudo escribir {out_path}: {e}"))?;
    } else {
        println!("{out_json}");
    }
    Ok(out_json)
}

fn main() -> ExitCode {
    match run() {
        Ok(_) => ExitCode::SUCCESS,
        Err(msg) => {
            eprintln!("error: {msg}");
            ExitCode::FAILURE
        }
    }
}
