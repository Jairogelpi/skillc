//! Binario principal unificado de `skillc` (C4.06).
//!
//! Delega íntegramente en [`skillc::cli::run_cli_with_exit`] y devuelve el código de salida
//! semántico correspondiente al estado de ejecución.

use std::process::ExitCode;

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match skillc::cli::run_cli_with_exit(&args) {
        Ok(out) => {
            println!("{}", out.stdout);
            ExitCode::from(out.exit_code)
        }
        Err(err) => {
            eprintln!("error: {err}");
            ExitCode::FAILURE
        }
    }
}
