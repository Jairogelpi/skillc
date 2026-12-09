use std::path::{Path, PathBuf};

use crate::registry::Effect;

use super::analyzer::{analyze_skill_path, analyze_skill_str};
use super::{
    ConstraintKind, ConstraintScope, ControlFlowKind, InstructionKind, OperationNature,
    ResourceKind, SEMANTIC_SCHEMA_VERSION, SemanticError, SemanticNeuralResolver,
    SemanticProvenance, UnconfiguredNeuralResolver,
};

#[test]
fn invoice_processing_separates_global_constraint_conditions_and_open_semantics() {
    let md = "\
---
name: invoice-processing
description: Procesa facturas, valida duplicados y genera informe fiscal.
---

# Invoice Processing

## Instructions

1. Lee todas las facturas del directorio.
2. Extrae proveedor, fecha, base imponible e IVA.
3. Comprueba si existen facturas duplicadas.
4. Si el importe supera 5.000 €, solicita aprobación.
5. Analiza posibles inconsistencias fiscales.
6. Genera un informe.
7. No modifiques los documentos originales.
";
    let model = analyze_skill_str(md, Path::new("invoice-processing/SKILL.md"), "inv", &[]);
    assert_eq!(model.schema_version, SEMANTIC_SCHEMA_VERSION);
    assert_eq!(model.source.skill_id, "invoice-processing");
    assert_eq!(model.source.title.as_deref(), Some("Invoice Processing"));
    assert_ne!(model.objectives.len(), 0);
    assert_eq!(model.objectives[0].provenance, SemanticProvenance::Explicit);

    // La prohibición global "No modifiques los documentos originales" se detecta como Global Prohibition con efecto WriteTask
    let global_prohib = model
        .constraints
        .iter()
        .find(|c| c.kind == ConstraintKind::Prohibition && c.scope == ConstraintScope::Global)
        .expect("debe detectar prohibición global");
    assert!(global_prohib.text.contains("No modifiques"));
    assert!(
        global_prohib
            .affected_effects
            .contains(&Effect::ModifyInput)
    );
    assert!(global_prohib.span.start_line >= 15);

    // La condición "Si el importe supera 5.000 €" aparece en control_flow
    assert!(
        model
            .control_flow
            .iter()
            .any(|cf| cf.kind == ControlFlowKind::Conditional
                && cf.condition_or_trigger.contains("5.000"))
    );

    // El análisis de inconsistencias se marca como ambigüedad que requiere Nivel 3 neuronal
    assert!(
        model
            .ambiguities
            .iter()
            .any(|a| a.needs_neural_resolution && a.reason.contains("inconsistencias"))
    );
    assert!(model.summary.neural_resolution_required);

    // Round-trip JSON limpio
    let json = serde_json::to_string_pretty(&model).expect("serializar semantic.json");
    let back: super::SemanticSkillModel =
        serde_json::from_str(&json).expect("deserializar semantic.json");
    assert_eq!(back, model);
}

#[test]
fn separates_examples_from_operational_instructions_and_detects_sibling_scripts() {
    let md = "\
---
name: sample-ops
description: Sample skill with scripts and examples.
---

# Sample Ops

## Instructions

1. Run `scripts/run.py` on the input folder.
2. Always confirm before deleting files.

## Examples

1. Never use this example as a global rule.
```bash
rm -rf /tmp/example
```
";
    let siblings = vec!["scripts/run.py".to_string()];
    let model = analyze_skill_str(
        md,
        Path::new("sample-ops/SKILL.md"),
        "sample-ops",
        &siblings,
    );

    assert_ne!(model.summary.operational_instructions, 0);
    assert_ne!(model.summary.example_blocks, 0);
    assert!(
        model
            .instructions
            .iter()
            .any(|i| i.kind == InstructionKind::Example && i.text.contains("example"))
    );
    // La regla dentro de Examples NO debe contaminar las restricciones operativas
    assert!(
        !model
            .constraints
            .iter()
            .any(|c| c.text.contains("Never use this example"))
    );
    assert!(
        model
            .constraints
            .iter()
            .any(|c| c.kind == ConstraintKind::Mandatory && c.text.contains("confirm before"))
    );

    let script_res = model
        .resources
        .iter()
        .find(|r| r.target == "scripts/run.py")
        .expect("debe detectar scripts/run.py");
    assert_eq!(script_res.kind, ResourceKind::Script);
    assert!(script_res.exists_in_skill_dir);
}

#[test]
fn unconfigured_neural_resolver_never_fabricates_or_calls_network() {
    let md = "# Minimal\n\n1. Compute total.\n";
    let model = analyze_skill_str(md, Path::new("min/SKILL.md"), "min", &[]);
    let resolver = UnconfiguredNeuralResolver;
    assert_eq!(resolver.provider_name(), "unconfigured");
    assert!(!resolver.is_available());
    let err = resolver.resolve(&model).unwrap_err();
    assert!(matches!(err, SemanticError::NeuralResolverUnavailable(_)));
}

#[test]
fn analyzes_real_skillsbench_dev_skills_when_present_locally() {
    let root = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    let base = root.join("data/raw/skillsbench_tasks/e92b502adf8b304b40fef0ef0471d32ba63be793");
    if !base.exists() {
        // En CI (sin data/raw/), el test pasa sin fallar.
        return;
    }

    let dc =
        analyze_skill_path(&base.join("energy-market-pricing/environment/skills/dc-power-flow"))
            .expect("analizar dc-power-flow");
    assert_eq!(dc.source.skill_id, "dc-power-flow");
    assert!(
        dc.resources
            .iter()
            .any(|r| r.target == "scripts/build_b_matrix.py" && r.exists_in_skill_dir)
    );
    assert!(
        dc.instructions
            .iter()
            .any(|i| i.kind == InstructionKind::Operational && i.nature == OperationNature::Execute)
    );

    let org =
        analyze_skill_path(&base.join("organize-messy-files/environment/skills/file-organizer"))
            .expect("analizar file-organizer");
    assert_eq!(org.source.skill_id, "file-organizer");
    assert_ne!(org.summary.example_blocks, 0);
    assert_ne!(org.summary.global_constraints, 0);
    assert!(org.summary.neural_resolution_required);

    let plan = analyze_skill_path(
        &base.join("organize-messy-files/environment/skills/planning-with-files"),
    )
    .expect("analizar planning-with-files");
    assert_eq!(plan.source.skill_id, "planning-with-files");
    assert!(
        plan.source
            .declared_allowed_tools
            .contains(&"Read".to_string())
    );
    assert!(
        plan.resources
            .iter()
            .any(|r| r.target == "scripts/check-complete.sh" && r.exists_in_skill_dir)
    );
}
