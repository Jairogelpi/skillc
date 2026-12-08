//! R6 — Efectos observables de una ejecución sobre su directorio de trabajo.
//!
//! El aislamiento (sin red, raíz de solo lectura, `/tmp` en memoria) lo imponen los permisos del contenedor. Lo
//! único escribible y persistente es el directorio de trabajo, así que comparar su contenido antes y después
//! basta para conocer todas las escrituras persistentes.

use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};

use crate::program::{Contract, FileFormat};

/// Contenido de un directorio: ruta relativa → SHA-256.
pub type Snapshot = BTreeMap<String, String>;

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct Effects {
    /// Ficheros nuevos o modificados.
    pub written: Vec<String>,
    pub deleted: Vec<String>,
    /// Escrituras que el contrato no permite.
    pub unauthorized: Vec<String>,
    /// Entradas o código modificados.
    pub modified_inputs: Vec<String>,
    pub missing_outputs: Vec<String>,
    /// Salidas JSON que no se pueden leer como JSON.
    pub invalid_outputs: Vec<String>,
}

impl Effects {
    #[must_use]
    pub fn ok(&self) -> bool {
        self.deleted.is_empty()
            && self.unauthorized.is_empty()
            && self.modified_inputs.is_empty()
            && self.missing_outputs.is_empty()
            && self.invalid_outputs.is_empty()
    }
}

/// Compara dos instantáneas. `parse_json(ruta)` dice si una salida JSON se puede leer.
#[must_use]
pub fn evaluate(
    before: &Snapshot,
    after: &Snapshot,
    contract: &Contract,
    parse_json: impl Fn(&str) -> bool,
) -> Effects {
    let written: Vec<String> = after
        .iter()
        .filter(|(k, v)| before.get(*k) != Some(*v))
        .map(|(k, _)| k.clone())
        .collect();
    let deleted = before
        .keys()
        .filter(|k| !after.contains_key(*k))
        .cloned()
        .collect();
    let unauthorized = written
        .iter()
        .filter(|w| !contract.allowed_writes.contains(w))
        .cloned()
        .collect();
    let modified_inputs = written
        .iter()
        .filter(|w| before.contains_key(*w))
        .cloned()
        .collect();
    let missing_outputs = contract
        .outputs
        .iter()
        .filter(|o| !after.contains_key(&o.path))
        .map(|o| o.path.clone())
        .collect();
    let invalid_outputs = contract
        .outputs
        .iter()
        .filter(|o| {
            o.format == FileFormat::Json && after.contains_key(&o.path) && !parse_json(&o.path)
        })
        .map(|o| o.path.clone())
        .collect();
    Effects {
        written,
        deleted,
        unauthorized,
        modified_inputs,
        missing_outputs,
        invalid_outputs,
    }
}
