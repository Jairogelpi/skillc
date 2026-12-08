//! Artefactos: los ficheros de código del programa compilado.
//!
//! La IR no guarda el contenido, solo su SHA-256: el código (que puede ser de terceros) viaja aparte, y el hash
//! garantiza que la IR y el código corresponden.

use std::fmt;

use serde::{Deserialize, Serialize};

use crate::syntax::{Language, ProvenanceLevel};

/// Ruta relativa del artefacto en el directorio de trabajo (p. ej. `"solve.py"`). Es su identificador.
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(transparent)]
pub struct ArtifactId(pub String);

impl fmt::Display for ArtifactId {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.0)
    }
}

/// SHA-256 en hexadecimal (64 caracteres en minúscula). El formato se comprueba al validar.
#[derive(Debug, Clone, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(transparent)]
pub struct Sha256(pub String);

impl Sha256 {
    #[must_use]
    pub fn is_well_formed(&self) -> bool {
        self.0.len() == 64
            && self
                .0
                .bytes()
                .all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
    }
}

/// De qué traza sale un artefacto (puede haber varias: un mismo fichero en varios programas).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ArtifactOrigin {
    /// Unidad de la traza (identificador del ensayo).
    pub unit: String,
    /// Nombre del fichero en la traza.
    pub file: String,
    pub provenance: ProvenanceLevel,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Artifact {
    pub id: ArtifactId,
    pub language: Language,
    pub sha256: Sha256,
    /// Procedencia. Vacía es un error: todo artefacto sale de alguna traza (o de una intervención registrada).
    pub origins: Vec<ArtifactOrigin>,
}
