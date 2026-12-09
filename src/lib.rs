//! skillc: compilador de habilidades de agentes a partir de trazas de ejecución.
//!
//! La biblioteca contiene el modelo y los análisis del compilador; el binario
//! (`src/main.rs`) es una demo que la consume.

pub mod autocompile;
pub mod cli;
pub mod compiler;
pub mod engine;
pub mod manifest;
pub mod optimizer;
pub mod program;
pub mod registry;
pub mod reuse;
pub mod runtime;
pub mod semantic;
pub mod state;
pub mod syntax;
pub mod trace;
pub mod value;
