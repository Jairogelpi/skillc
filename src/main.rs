mod trace;

use trace::TraceStep;

fn main() {
    let step = TraceStep {
        id: 1,
        operation: String::from("get_revenue"),
        input: String::from("company_a"),
        output: String::from("100000"),
    };

    println!("ID: {}", step.id);
    println!("Operation: {}", step.operation);
    println!("Input: {}", step.input);
    println!("Output: {}", step.output);
}
