use skillc::trace::{EffectKind, OperationKind, TraceStep};
use skillc::value::{Fields, TraceValue};

fn main() {
    let steps = profitability_trace();

    print_summary(&steps);
    println!();
    print_revenue_lookup(&steps);
}

/// Ejecución hipotética observada del ejemplo de rentabilidad.
///
/// No ejecutamos estas operaciones: representamos lo que el agente hizo.
/// Ejecutor y efecto se declaran a mano.
/// Unidades: céntimos (`_cents`) y puntos básicos (`_bps`, 1 bp = 0,01 %).
fn profitability_trace() -> [TraceStep; 5] {
    [
        TraceStep {
            id: 1,
            kind: OperationKind::Tool,
            effect: EffectKind::Read,
            operation: String::from("get_revenue"),
            input: Fields::from([(
                String::from("company_id"),
                TraceValue::Text(String::from("company_a")),
            )]),
            output: Fields::from([(
                String::from("revenue_cents"),
                TraceValue::Integer(10_000_000),
            )]),
        },
        TraceStep {
            id: 2,
            kind: OperationKind::Tool,
            effect: EffectKind::Read,
            operation: String::from("get_expenses"),
            input: Fields::from([(
                String::from("company_id"),
                TraceValue::Text(String::from("company_a")),
            )]),
            output: Fields::from([(
                String::from("expenses_cents"),
                TraceValue::Integer(8_000_000),
            )]),
        },
        TraceStep {
            id: 3,
            kind: OperationKind::Compute,
            effect: EffectKind::NoExternalEffect,
            operation: String::from("compute_profit"),
            input: Fields::from([
                (
                    String::from("revenue_cents"),
                    TraceValue::Integer(10_000_000),
                ),
                (
                    String::from("expenses_cents"),
                    TraceValue::Integer(8_000_000),
                ),
            ]),
            output: Fields::from([(String::from("profit_cents"), TraceValue::Integer(2_000_000))]),
        },
        TraceStep {
            id: 4,
            kind: OperationKind::Compute,
            effect: EffectKind::NoExternalEffect,
            operation: String::from("compute_margin"),
            input: Fields::from([
                (String::from("profit_cents"), TraceValue::Integer(2_000_000)),
                (
                    String::from("revenue_cents"),
                    TraceValue::Integer(10_000_000),
                ),
            ]),
            output: Fields::from([(String::from("margin_bps"), TraceValue::Integer(2_000))]),
        },
        TraceStep {
            id: 5,
            kind: OperationKind::Llm,
            effect: EffectKind::NoExternalEffect,
            operation: String::from("interpret_results"),
            input: Fields::from([
                (String::from("profit_cents"), TraceValue::Integer(2_000_000)),
                (String::from("margin_bps"), TraceValue::Integer(2_000)),
            ]),
            output: Fields::from([(
                String::from("summary"),
                TraceValue::Text(String::from("La empresa es rentable")),
            )]),
        },
    ]
}

/// Imprime la tabla ejecutor/efecto y el resumen de la traza.
fn print_summary(steps: &[TraceStep]) {
    let mut llm_steps = 0;
    let mut external_reads = 0;
    let mut potential_writes = 0;

    println!("{:<4}{:<10}{:<18}OPERATION", "ID", "EXECUTOR", "EFFECT");

    for step in steps {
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

/// Acceso tipado a un argumento: sin interpretar texto ni llamar a un LLM.
fn print_revenue_lookup(steps: &[TraceStep]) {
    let profit_step = &steps[2];
    let revenue = profit_step.input.get("revenue_cents");

    println!("{revenue:?}");

    match revenue {
        Some(TraceValue::Integer(value)) => {
            println!("Ingresos en céntimos: {value}");
        }
        Some(_) => {
            println!("Tipo de dato inesperado");
        }
        None => {
            println!("No se encontraron los ingresos");
        }
    }
}
