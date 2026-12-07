use skillc::trace::{EffectKind, OperationKind, TraceStep};

fn main() {
    // La traza del ejemplo de rentabilidad: lo que el agente realmente hizo.
    // De momento, ejecutor y efecto se declaran a mano.
    let steps = [
        TraceStep {
            id: 1,
            kind: OperationKind::Tool,
            effect: EffectKind::Read,
            operation: String::from("get_revenue"),
            input: String::from("company_a"),
            output: String::from("100000"),
        },
        TraceStep {
            id: 2,
            kind: OperationKind::Tool,
            effect: EffectKind::Read,
            operation: String::from("get_expenses"),
            input: String::from("company_a"),
            output: String::from("80000"),
        },
        TraceStep {
            id: 3,
            kind: OperationKind::Compute,
            effect: EffectKind::NoExternalEffect,
            operation: String::from("compute_profit"),
            input: String::from("100000 - 80000"),
            output: String::from("20000"),
        },
        TraceStep {
            id: 4,
            kind: OperationKind::Compute,
            effect: EffectKind::NoExternalEffect,
            operation: String::from("compute_margin"),
            input: String::from("20000 / 100000"),
            output: String::from("0.20"),
        },
        TraceStep {
            id: 5,
            kind: OperationKind::Llm,
            effect: EffectKind::NoExternalEffect,
            operation: String::from("interpret_results"),
            input: String::from("profit=20000, margin=0.20"),
            output: String::from("La empresa es rentable"),
        },
    ];

    let mut llm_steps = 0;
    let mut external_reads = 0;
    let mut potential_writes = 0;

    println!("{:<4}{:<10}{:<18}OPERATION", "ID", "EXECUTOR", "EFFECT");

    for step in &steps {
        println!(
            "{:<4}{:<10}{:<18}{}",
            step.id,
            format!("{:?}", step.kind),
            format!("{:?}", step.effect),
            step.operation
        );

        if step.kind.requires_llm() {
            llm_steps += 1;
        }
        if step.effect == EffectKind::Read {
            external_reads += 1;
        }
        if step.effect.may_modify_external_state() {
            potential_writes += 1;
        }
    }

    println!();
    println!("Total steps: {}", steps.len());
    println!("LLM steps: {llm_steps}");
    println!("External reads: {external_reads}");
    println!("Potential external writes: {potential_writes}");
}
