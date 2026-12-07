//! Frontends de Python en Rust: rustpython-parser 0.4 y ruff_python_parser 0.0.23.
//!
//! Para cada payload se mide si parsea, el error, la latencia y dos rasgos estructurales comparables entre
//! parsers: número de sentencias de nivel superior y módulos importados en el nivel superior.

use serde_json::{Value, json};

pub fn analyze(code: &str) -> Value {
    json!({
        "rustpython": rustpython(code),
        "ruff": ruff(code),
    })
}

#[cfg(feature = "rustpython")]
fn rustpython(code: &str) -> Value {
    use rustpython_parser::{Mode, ast, parse};
    let start = std::time::Instant::now();
    let result = parse(code, Mode::Module, "<payload>");
    let us = crate::micros(start);
    match result {
        Ok(ast::Mod::Module(module)) => {
            let mut imports = Vec::new();
            for stmt in &module.body {
                match stmt {
                    ast::Stmt::Import(s) => {
                        imports.extend(s.names.iter().map(|a| a.name.to_string()))
                    }
                    ast::Stmt::ImportFrom(s) => {
                        let level = s.level.map_or(0, |l| l.to_u32());
                        let module = s
                            .module
                            .as_ref()
                            .map(ToString::to_string)
                            .unwrap_or_default();
                        imports.push(format!("{}{module}", ".".repeat(level as usize)));
                    }
                    _ => {}
                }
            }
            json!({"ok": true, "us": us, "stmts": module.body.len(), "imports": imports})
        }
        Ok(_) => json!({"ok": false, "us": us, "error": "modo inesperado"}),
        Err(e) => json!({"ok": false, "us": us, "error": e.to_string()}),
    }
}

#[cfg(not(feature = "rustpython"))]
fn rustpython(_: &str) -> Value {
    Value::Null
}

#[cfg(feature = "ruff")]
fn ruff(code: &str) -> Value {
    use ruff_python_ast::{Mod, PythonVersion, Stmt};
    use ruff_python_parser::{Mode, ParseOptions, parse_unchecked};
    let start = std::time::Instant::now();
    // Dialecto del intérprete original de SkillsBench: Python 3.12.
    let parsed = parse_unchecked(
        code,
        ParseOptions::from(Mode::Module).with_target_version(PythonVersion::PY312),
    );
    let us = crate::micros(start);
    let errors: Vec<String> = parsed.errors().iter().map(ToString::to_string).collect();
    let unsupported: Vec<String> = parsed
        .unsupported_syntax_errors()
        .iter()
        .map(ToString::to_string)
        .collect();
    let mut imports = Vec::new();
    let mut stmts = 0;
    if let Mod::Module(module) = parsed.syntax() {
        stmts = module.body.len();
        for stmt in &module.body {
            match stmt {
                Stmt::Import(s) => imports.extend(s.names.iter().map(|a| a.name.to_string())),
                Stmt::ImportFrom(s) => {
                    let module = s
                        .module
                        .as_ref()
                        .map(ToString::to_string)
                        .unwrap_or_default();
                    imports.push(format!("{}{module}", ".".repeat(s.level as usize)));
                }
                _ => {}
            }
        }
    }
    json!({
        "ok": errors.is_empty(),
        "ok_py312": errors.is_empty() && unsupported.is_empty(),
        "us": us,
        "error": errors.first(),
        "unsupported": unsupported,
        "stmts": stmts,
        "imports": imports,
    })
}

#[cfg(not(feature = "ruff"))]
fn ruff(_: &str) -> Value {
    Value::Null
}
