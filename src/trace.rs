/// Quién ejecutó una operación de la traza.
///
/// Es la primera distinción que necesita el compilador: qué pasos dependen
/// de un modelo de lenguaje y cuáles podrían ejecutarse sin él.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum OperationKind {
    /// Llamada a un modelo de lenguaje: interpretar, decidir, redactar.
    Llm,
    /// Llamada a una herramienta o API externa: consultar ingresos, gastos...
    Tool,
    /// Cálculo puro en código: misma entrada, misma salida.
    Compute,
}

impl OperationKind {
    /// ¿Necesita esta operación un LLM para ejecutarse?
    ///
    /// Solo las operaciones `Llm` lo necesitan: `Tool` y `Compute` son
    /// candidatas a compilarse a código.
    #[must_use]
    pub fn requires_llm(self) -> bool {
        match self {
            OperationKind::Llm => true,
            OperationKind::Tool | OperationKind::Compute => false,
        }
    }
}

/// Un paso individual de una traza de ejecución.
#[derive(Debug)]
pub struct TraceStep {
    pub id: u64,
    pub kind: OperationKind,
    pub operation: String,
    pub input: String,
    pub output: String,
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_llm_operations_require_an_llm() {
        assert!(OperationKind::Llm.requires_llm());
        assert!(!OperationKind::Tool.requires_llm());
        assert!(!OperationKind::Compute.requires_llm());
    }
}
