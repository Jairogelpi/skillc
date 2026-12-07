mod trace;

use trace::{OperationKind, TraceStep};

fn main() {
    // La traza del ejemplo de rentabilidad: lo que el agente realmente hizo.
    let steps = [
        TraceStep {
            id: 1,
            kind: OperationKind::Tool,
            operation: String::from("get_revenue"),
            input: String::from("company_a"),
            output: String::from("100000"),
        },
        TraceStep {
            id: 2,
            kind: OperationKind::Tool,
            operation: String::from("get_expenses"),
            input: String::from("company_a"),
            output: String::from("80000"),
        },
        TraceStep {
            id: 3,
            kind: OperationKind::Compute,
            operation: String::from("compute_profit"),
            input: String::from("100000 - 80000"),
            output: String::from("20000"),
        },
        TraceStep {
            id: 4,
            kind: OperationKind::Compute,
            operation: String::from("compute_margin"),
            input: String::from("20000 / 100000"),
            output: String::from("0.20"),
        },
        TraceStep {
            id: 5,
            kind: OperationKind::Llm,
            operation: String::from("interpret_results"),
            input: String::from("profit=20000, margin=0.20"),
            output: String::from("La empresa es rentable"),
        },
    ];

    let mut llm_calls = 0;

    for step in &steps {
        println!(
            "[{}] {:<8} {:<18} {} -> {}",
            step.id,
            format!("{:?}", step.kind),
            step.operation,
            step.input,
            step.output
        );

        if step.kind.requires_llm() {
            llm_calls += 1;
        }
    }

    println!();
    println!("Pasos: {} | Requieren LLM: {}", steps.len(), llm_calls);
}
