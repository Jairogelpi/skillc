//! Valores tipados que circulan entre las operaciones de una traza.

use std::collections::BTreeMap;

/// Un valor observado en la entrada o la salida de una operación.
///
/// Es un tipo suma (ADT): cada variante contiene un dato de un tipo distinto,
/// así que `Integer(100)` y `Text("100")` son valores diferentes.
///
/// Decisión provisional de laboratorio: no hay `f64` para evitar errores de
/// representación en coma flotante; las magnitudes se expresan como enteros
/// con unidades explícitas en el nombre del campo (`_cents`, `_bps`).
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum TraceValue {
    Integer(i64),
    Text(String),
    Boolean(bool),
}

/// Argumentos o resultados de una operación, identificados por nombre.
///
/// `BTreeMap` (y no `HashMap`) para tener un orden estable al inspeccionar,
/// comparar y serializar las trazas.
pub type Fields = BTreeMap<String, TraceValue>;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn integer_and_text_are_different() {
        assert_ne!(
            TraceValue::Integer(100),
            TraceValue::Text(String::from("100"))
        );
    }

    #[test]
    fn fields_preserve_value_types() {
        let fields = Fields::from([
            (String::from("amount"), TraceValue::Integer(100)),
            (String::from("approved"), TraceValue::Boolean(true)),
        ]);

        assert_eq!(fields.get("amount"), Some(&TraceValue::Integer(100)));
        assert_eq!(fields.get("approved"), Some(&TraceValue::Boolean(true)));
    }

    #[test]
    fn missing_field_returns_none() {
        let fields = Fields::new();

        assert_eq!(fields.get("unknown"), None);
    }
}
