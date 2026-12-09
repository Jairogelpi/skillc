//! Strategy Optimizer genérico (C2.02.03): selección automática de estrategias de ejecución
//! bajo restricciones duras de efectos, calidad conservadora, cobertura, latencia y dependencias.

pub mod model;
pub mod solver;

#[cfg(test)]
mod tests;

pub use model::{
    AbstentionReport, CascadeSpec, CostBreakdown, Decision, InteractionPenalty,
    OptimizationOutcome, OptimizationProblem, OptimizerError, RejectedCandidate, RejectionReason,
    ReuseCostModel, ReuseSpec, SelectedPlan, UnitStrategy,
};
pub use solver::{optimize, optimize_exhaustive};
