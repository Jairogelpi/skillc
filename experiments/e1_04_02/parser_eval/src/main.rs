//! E1.04.02.02 — Evaluación de parsers sobre comandos reales de agentes.
//!
//! Herramienta de medición, no parte de `skillc`. Lee JSONL `{"id": ..., "text": ...}` y escribe JSONL con el
//! resultado de cada parser. **Nunca ejecuta** el texto analizado: solo lo parsea.
//!
//! Modos:
//!   bash     <in> <out>   tree-sitter-bash + extracción de comandos simples y payloads (feature `bash`)
//!   outer    <in> <out>   desenvuelve la capa de citado POSIX de Codex (shlex 1.x y 2.x, con ida y vuelta)
//!   pwsh-ts  <in> <out>   tree-sitter-powershell (feature `powershell-ts`)
//!   python   <in> <out>   rustpython-parser y ruff_python_parser (features `rustpython`, `ruff`)
//!   dump-bash <file> | dump-pwsh <file>   imprime el árbol (para inspección manual)

#[cfg(feature = "bash")]
mod bash;
mod outer;
#[cfg(feature = "powershell-ts")]
mod pwsh_ts;
mod python;
#[cfg(any(feature = "bash", feature = "powershell-ts"))]
mod tree;

use std::io::{BufRead, BufWriter, Write};
use std::time::Instant;

use serde_json::Value;

/// Microsegundos transcurridos desde `start`.
pub fn micros(start: Instant) -> u64 {
    u64::try_from(start.elapsed().as_micros()).unwrap_or(u64::MAX)
}

fn run_jsonl(input: &str, output: &str, f: &mut dyn FnMut(&str) -> Value) {
    let reader = std::io::BufReader::new(std::fs::File::open(input).expect("abrir entrada"));
    let mut writer = BufWriter::new(std::fs::File::create(output).expect("crear salida"));
    let mut n = 0usize;
    for line in reader.lines() {
        let line = line.expect("leer línea");
        if line.trim().is_empty() {
            continue;
        }
        let record: Value = serde_json::from_str(&line).expect("JSON válido");
        let text = record["text"].as_str().expect("campo text");
        let mut result = f(text);
        result["id"] = record["id"].clone();
        serde_json::to_writer(&mut writer, &result).expect("escribir");
        writer.write_all(b"\n").expect("escribir");
        n += 1;
    }
    eprintln!("{n} registros -> {output}");
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let mode = args.get(1).map(String::as_str).unwrap_or_default();
    let arg = |i: usize| args.get(i).map(String::as_str).expect("faltan argumentos");
    match mode {
        "outer" => run_jsonl(arg(2), arg(3), &mut outer::analyze),
        "python" => run_jsonl(arg(2), arg(3), &mut python::analyze),
        #[cfg(feature = "bash")]
        "bash" => {
            let mut parser = bash::new_parser();
            run_jsonl(arg(2), arg(3), &mut |text| bash::analyze(&mut parser, text));
        }
        #[cfg(feature = "bash")]
        "dump-bash" => {
            let src = std::fs::read_to_string(arg(2)).expect("leer fichero");
            let tree = bash::new_parser().parse(&src, None).expect("parse");
            tree::dump(tree.root_node(), &src, 0);
        }
        #[cfg(feature = "powershell-ts")]
        "pwsh-ts" => {
            let mut parser = pwsh_ts::new_parser();
            run_jsonl(arg(2), arg(3), &mut |text| {
                pwsh_ts::analyze(&mut parser, text)
            });
        }
        #[cfg(feature = "powershell-ts")]
        "dump-pwsh" => {
            let src = std::fs::read_to_string(arg(2)).expect("leer fichero");
            let tree = pwsh_ts::new_parser().parse(&src, None).expect("parse");
            tree::dump(tree.root_node(), &src, 0);
        }
        _ => {
            eprintln!(
                "uso: parser_eval <bash|outer|pwsh-ts|python> <in.jsonl> <out.jsonl> | dump-bash|dump-pwsh <file>"
            );
            std::process::exit(2);
        }
    }
}
