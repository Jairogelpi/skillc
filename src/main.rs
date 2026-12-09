//! Binario principal unificado de `skillc` (C4.05).
//!
//! Delega íntegramente en [`skillc::cli::run_cli`], que a su vez orquesta [`skillc::engine::SkillEngine`].

use std::process::ExitCode;

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match skillc::cli::run_cli(&args) {
        Ok(out) => {
            println!("{out}");
            ExitCode::SUCCESS
        }
        Err(err) => {
            eprintln!("error: {err}");
            ExitCode::FAILURE
        }
    }
}
