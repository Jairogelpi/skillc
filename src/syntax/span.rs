//! Posiciones en el texto original.

use serde::{Deserialize, Serialize};

/// Rango de bytes `[start, end)` dentro del texto de **una** capa ([`Layer::text`](super::Layer::text)).
///
/// - **Bytes UTF-8, no caracteres**: es lo que devuelven tree-sitter y ruff, y permite cortar el texto en O(1).
///   La línea y la columna se calculan cuando se necesitan.
/// - **`u32`, no `usize`**: ocupa la mitad en 64 bits y ningún comando se acerca a 4 GiB.
/// - **Relativo a la capa**: el código de un `python3 -c '…'` se decodifica (se quitan comillas y escapes), así
///   que no es un trozo literal del comando. Cada capa tiene su propio texto, y sus rangos se refieren a él.
///
/// Los campos son públicos y no se valida `start <= end` al construir: [`SourceSpan::slice`] devuelve `None`
/// para un rango inválido e [`Invocation::validate`](super::Invocation::validate) lo comprueba.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub struct SourceSpan {
    pub start: u32,
    pub end: u32,
}

impl SourceSpan {
    #[must_use]
    pub fn new(start: u32, end: u32) -> Self {
        Self { start, end }
    }

    /// El texto que cubre este rango en `text`, o `None` si se sale del texto, `start > end` o corta un carácter
    /// UTF-8 por la mitad.
    #[must_use]
    pub fn slice(self, text: &str) -> Option<&str> {
        text.get(self.start as usize..self.end as usize)
    }

    /// ¿Está `other` completamente dentro de este rango?
    #[must_use]
    pub fn contains(self, other: SourceSpan) -> bool {
        self.start <= other.start && other.end <= self.end
    }
}
