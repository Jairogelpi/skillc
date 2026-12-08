//! R1–R2 — Carga del artefacto congelado y comprobación de su integridad.
//!
//! El paquete (`freeze.py`) contiene `program.json`, `build.json`, `request.json`, `selection.json`,
//! `checks.json`, `manifest.json` y el código (`code/original/`, `code/compiled/`). Antes de ejecutar nada, el
//! runtime comprueba:
//!
//! | Id | Comprobación |
//! | :--- | :--- |
//! | `manifest` | Cada fichero del manifiesto existe y tiene su SHA-256 (y el manifiesto, el esperado si se indica) |
//! | `ir_valid` | `SkillProgram::validate()`: consistencia interna de la IR |
//! | `original_sha256` | El código original tiene el SHA-256 de los artefactos de la IR |
//! | `compiled_sha256` | El código compilado tiene el SHA-256 de `build.json`, y su origen es el artefacto de la IR |
//! | `edits_match_ir` | Cada sustitución de `build.json` es una aparición `Bound` de la IR, y al revés |
//! | `derivation` | El compilado es **exactamente** el original con esas sustituciones y el preludio conocido |
//! | `request_slots` | Los huecos de la plantilla son los parámetros expuestos de la IR |
//!
//! Lo comprobado es la **procedencia** del código que se ejecutará, no su corrección.

use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};
use serde_json::Value;

use super::request::{RequestSpec, slot_names};
use crate::compiler::sha256;
use crate::compiler::transform::{Edit, PRELUDE};
use crate::program::{BindingStatus, SkillProgram};

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct BuildFile {
    pub file: String,
    pub source_sha256: String,
    pub compiled_sha256: String,
    pub edits: Vec<Edit>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Build {
    #[serde(default)]
    pub compiler_version: Option<String>,
    pub unit: String,
    pub prelude: String,
    pub files: Vec<BuildFile>,
}

/// Un artefacto compilado y congelado, cargado en memoria.
#[derive(Debug, Clone)]
pub struct Bundle {
    pub dir: PathBuf,
    pub program: SkillProgram,
    pub build: Build,
    pub request: RequestSpec,
    pub selection: Value,
    pub checks: Value,
    pub manifest: Value,
    pub manifest_sha256: String,
}

/// Resultado de una comprobación de integridad.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct IntegrityCheck {
    pub id: String,
    pub pass: bool,
    pub details: Vec<String>,
}

fn read(dir: &Path, name: &str) -> Result<Vec<u8>, String> {
    fs::read(dir.join(name)).map_err(|e| format!("{name}: {e}"))
}

fn json<T: serde::de::DeserializeOwned>(dir: &Path, name: &str) -> Result<T, String> {
    serde_json::from_slice(&read(dir, name)?).map_err(|e| format!("{name}: {e}"))
}

impl Bundle {
    /// Carga el paquete.
    ///
    /// # Errors
    ///
    /// Un fichero falta o no se puede leer como se espera.
    pub fn load(dir: &Path) -> Result<Self, String> {
        let manifest_bytes = read(dir, "manifest.json")?;
        Ok(Self {
            dir: dir.to_path_buf(),
            program: json(dir, "program.json")?,
            build: json(dir, "build.json")?,
            request: json(dir, "request.json")?,
            selection: json(dir, "selection.json")?,
            checks: json(dir, "checks.json")?,
            manifest: serde_json::from_slice(&manifest_bytes)
                .map_err(|e| format!("manifest.json: {e}"))?,
            manifest_sha256: sha256::hex(&manifest_bytes),
        })
    }

    /// ¿La selección del compilador quedó indeterminada (varios grupos de salidas incompatibles)?
    #[must_use]
    pub fn underdetermined(&self) -> bool {
        self.selection
            .get("underdetermined")
            .and_then(Value::as_bool)
            .unwrap_or(false)
    }

    /// Ruta del código compilado de un artefacto.
    #[must_use]
    pub fn compiled_path(&self, file: &str) -> PathBuf {
        self.dir.join("code").join("compiled").join(file)
    }

    /// Todas las comprobaciones de integridad (no se detiene en la primera).
    #[must_use]
    pub fn verify(&self, expected_manifest: Option<&str>) -> Vec<IntegrityCheck> {
        vec![
            self.check_manifest(expected_manifest),
            check(
                "ir_valid",
                self.program
                    .validate()
                    .err()
                    .map(|es| es.iter().map(ToString::to_string).collect()),
            ),
            self.check_original(),
            self.check_compiled(),
            self.check_edits_match_ir(),
            self.check_derivation(),
            self.check_slots(),
        ]
    }

    fn check_manifest(&self, expected: Option<&str>) -> IntegrityCheck {
        let mut errors = Vec::new();
        if let Some(e) = expected {
            if e != self.manifest_sha256 {
                errors.push(format!(
                    "manifiesto {} ≠ esperado {e}",
                    self.manifest_sha256
                ));
            }
        }
        match self.manifest.get("files").and_then(Value::as_object) {
            None => errors.push("el manifiesto no lista ficheros".to_owned()),
            Some(files) => {
                for (name, digest) in files {
                    match fs::read(self.dir.join(name)) {
                        Ok(bytes) if Some(sha256::hex(&bytes).as_str()) == digest.as_str() => {}
                        Ok(_) => errors.push(format!("{name}: SHA-256 distinto del manifiesto")),
                        Err(e) => errors.push(format!("{name}: {e}")),
                    }
                }
            }
        }
        check("manifest", Some(errors))
    }

    fn check_original(&self) -> IntegrityCheck {
        let errors = self
            .program
            .artifacts
            .iter()
            .filter_map(
                |a| match fs::read(self.dir.join("code").join("original").join(&a.id.0)) {
                    Ok(b) if sha256::hex(&b) == a.sha256.0 => None,
                    Ok(_) => Some(format!("{}: SHA-256 distinto del de la IR", a.id.0)),
                    Err(e) => Some(format!("{}: {e}", a.id.0)),
                },
            )
            .collect();
        check("original_sha256", Some(errors))
    }

    fn check_compiled(&self) -> IntegrityCheck {
        let ir: BTreeMap<&str, &str> = self
            .program
            .artifacts
            .iter()
            .map(|a| (a.id.0.as_str(), a.sha256.0.as_str()))
            .collect();
        let mut errors = Vec::new();
        let listed: BTreeSet<&str> = self.build.files.iter().map(|f| f.file.as_str()).collect();
        if listed != ir.keys().copied().collect() {
            errors.push("build.json no lista exactamente los artefactos de la IR".to_owned());
        }
        for f in &self.build.files {
            if ir.get(f.file.as_str()) != Some(&f.source_sha256.as_str()) {
                errors.push(format!(
                    "{}: el origen de build.json no es el artefacto de la IR",
                    f.file
                ));
            }
            match fs::read(self.compiled_path(&f.file)) {
                Ok(b) if sha256::hex(&b) == f.compiled_sha256 => {}
                Ok(_) => errors.push(format!(
                    "{}: SHA-256 compilado distinto de build.json",
                    f.file
                )),
                Err(e) => errors.push(format!("{}: {e}", f.file)),
            }
        }
        check("compiled_sha256", Some(errors))
    }

    fn check_edits_match_ir(&self) -> IntegrityCheck {
        let bound: BTreeSet<(String, u32, u32, String)> = self
            .program
            .parameters
            .iter()
            .flat_map(|p| {
                p.occurrences
                    .iter()
                    .filter(|o| o.status == BindingStatus::Bound)
                    .map(|o| {
                        (
                            o.artifact.0.clone(),
                            o.span.start,
                            o.span.end,
                            p.name.0.clone(),
                        )
                    })
            })
            .collect();
        let edits: BTreeSet<(String, u32, u32, String)> = self
            .build
            .files
            .iter()
            .flat_map(|f| &f.edits)
            .map(|e| {
                let span = |x: usize| u32::try_from(x).unwrap_or(u32::MAX);
                (
                    e.file.clone(),
                    span(e.start),
                    span(e.end),
                    e.parameter.clone(),
                )
            })
            .collect();
        let errors = if bound == edits {
            vec![]
        } else {
            vec![format!(
                "{} apariciones vinculadas en la IR frente a {} sustituciones en build.json, o no coinciden",
                bound.len(),
                edits.len()
            )]
        };
        check("edits_match_ir", Some(errors))
    }

    fn check_derivation(&self) -> IntegrityCheck {
        let mut errors = Vec::new();
        if self.build.prelude != PRELUDE {
            errors.push("el preludio de build.json no es el que conoce este runtime".to_owned());
        }
        for f in &self.build.files {
            let original = fs::read_to_string(self.dir.join("code").join("original").join(&f.file));
            let compiled = fs::read_to_string(self.compiled_path(&f.file));
            let (Ok(original), Ok(compiled)) = (original, compiled) else {
                errors.push(format!("{}: no se puede leer como texto", f.file));
                continue;
            };
            if let Err(e) = derive(&original, &f.edits, &compiled) {
                errors.push(format!("{}: {e}", f.file));
            }
        }
        check("derivation", Some(errors))
    }

    fn check_slots(&self) -> IntegrityCheck {
        let names: BTreeSet<String> = slot_names(&self.program).into_iter().collect();
        let in_template: BTreeSet<String> = names
            .iter()
            .filter(|n| self.request.template.contains(&format!("{{{{{n}}}}}")))
            .cloned()
            .collect();
        let mut errors = Vec::new();
        if in_template != names {
            errors.push(format!(
                "parámetros sin hueco en la plantilla: {:?}",
                names.difference(&in_template)
            ));
        }
        let outputs: Vec<&String> = self
            .program
            .contract
            .outputs
            .iter()
            .map(|o| &o.path)
            .collect();
        if outputs != self.request.outputs.iter().collect::<Vec<_>>() {
            errors.push("las salidas de request.json no son las del contrato".to_owned());
        }
        check("request_slots", Some(errors))
    }
}

fn check(id: &str, errors: Option<Vec<String>>) -> IntegrityCheck {
    let details = errors.unwrap_or_default();
    IntegrityCheck {
        id: id.to_owned(),
        pass: details.is_empty(),
        details,
    }
}

/// Comprueba que `compiled` es `original` con las sustituciones `edits` y, si hay alguna, el preludio insertado.
///
/// # Errors
///
/// Describe la primera discrepancia.
pub fn derive(original: &str, edits: &[Edit], compiled: &str) -> Result<(), String> {
    let mut applied = original.to_owned();
    let mut sorted: Vec<&Edit> = edits.iter().collect();
    sorted.sort_by_key(|e| std::cmp::Reverse(e.start));
    for e in sorted {
        if applied.get(e.start..e.end) != Some(e.original.as_str()) {
            return Err(format!(
                "la sustitución en {} no corresponde al original",
                e.start
            ));
        }
        applied.replace_range(e.start..e.end, &e.replacement);
    }
    if edits.is_empty() {
        return if compiled == original {
            Ok(())
        } else {
            Err("sin sustituciones, pero el código cambió".into())
        };
    }
    let i = compiled.find(PRELUDE).ok_or("falta el preludio")?;
    let without = format!("{}{}", &compiled[..i], &compiled[i + PRELUDE.len()..]);
    if without == applied {
        Ok(())
    } else {
        Err("el compilado no se deriva del original con sus sustituciones".into())
    }
}
