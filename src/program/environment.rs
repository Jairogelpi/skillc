//! Entorno de ejecución: lo necesario para reproducir la ejecución bit a bit (salvo el no determinismo de los
//! propios resolutores).

use serde::{Deserialize, Serialize};

use crate::syntax::Language;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Interpreter {
    pub language: Language,
    /// Versión exacta, p. ej. `"3.12.3"`.
    pub version: String,
}

/// Un paquete con versión exacta (sin rangos: la instalación debe ser repetible).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Package {
    pub name: String,
    pub version: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Environment {
    /// Imagen base, idealmente fijada por digest (`ubuntu:24.04@sha256:…`).
    pub base_image: String,
    pub interpreter: Interpreter,
    pub packages: Vec<Package>,
    /// Directorio de trabajo absoluto (p. ej. `"/root"`).
    pub workdir: String,
}
