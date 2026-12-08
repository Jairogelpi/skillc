//! Validación de la IR de programa y orden de ejecución.
//!
//! [`SkillProgram::validate`] **reúne todos** los errores en lugar de parar en el primero: quien corrige una IR
//! generada quiere la lista completa. Cada error es una variante de [`ValidationError`], un tipo propio que
//! implementa [`std::error::Error`] a mano (sin dependencias como `thiserror`).

use std::collections::{BTreeMap, BTreeSet};
use std::fmt;

use super::{
    ArtifactId, BindingStatus, Evidence, ExecutionStep, Exposure, IR_VERSION, ParamValue,
    ParameterName, RuleKind, SkillProgram, StepId,
};

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ValidationError {
    UnsupportedVersion {
        found: u32,
    },
    Empty {
        field: &'static str,
    },
    Duplicate {
        kind: &'static str,
        id: String,
    },
    InvalidPath {
        context: String,
        path: String,
    },
    MalformedDigest {
        artifact: ArtifactId,
    },
    MissingOrigin {
        artifact: ArtifactId,
    },
    UnknownArtifact {
        context: String,
        artifact: ArtifactId,
    },
    UnknownStep {
        context: String,
        step: StepId,
    },
    Cycle {
        steps: Vec<StepId>,
    },
    NotNormalized {
        context: String,
    },
    ObservedNotAdmitted {
        parameter: ParameterName,
    },
    /// La transformación del valor observado no reproduce el literal: la vinculación no se sostiene.
    LiteralMismatch {
        parameter: ParameterName,
        occurrence: usize,
        expected: Option<ParamValue>,
    },
    InvalidSpan {
        parameter: ParameterName,
        occurrence: usize,
    },
    BoundWithoutEvidence {
        parameter: ParameterName,
        occurrence: usize,
    },
    ManualWithoutNote {
        parameter: ParameterName,
        occurrence: usize,
    },
    BoundButFixed {
        parameter: ParameterName,
        occurrence: usize,
    },
    /// Dos apariciones vinculadas se solapan en el mismo artefacto: la sustitución sería ambigua.
    OverlappingBindings {
        artifact: ArtifactId,
    },
    UnauthorizedWrite {
        step: StepId,
        path: String,
    },
    UnauthorizedRead {
        step: StepId,
        path: String,
    },
    /// Un paso lee lo que escribe otro sin depender (transitivamente) de él.
    MissingDependency {
        step: StepId,
        path: String,
        producer: StepId,
    },
    OutputNotAllowed {
        path: String,
    },
    OutputNeverWritten {
        path: String,
    },
    ZeroRejectionCode,
}

impl fmt::Display for ValidationError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::UnsupportedVersion { found } => {
                write!(
                    f,
                    "versión de IR {found} no soportada (se espera {IR_VERSION})"
                )
            }
            Self::Empty { field } => write!(f, "{field} está vacío"),
            Self::Duplicate { kind, id } => write!(f, "{kind} duplicado: {id}"),
            Self::InvalidPath { context, path } => write!(f, "{context}: ruta no válida {path:?}"),
            Self::MalformedDigest { artifact } => write!(f, "{artifact}: SHA-256 mal formado"),
            Self::MissingOrigin { artifact } => write!(f, "{artifact}: sin procedencia"),
            Self::UnknownArtifact { context, artifact } => {
                write!(f, "{context}: artefacto desconocido {artifact}")
            }
            Self::UnknownStep { context, step } => write!(f, "{context}: paso desconocido {step}"),
            Self::Cycle { steps } => {
                let names: Vec<&str> = steps.iter().map(|s| s.0.as_str()).collect();
                write!(f, "ciclo de dependencias entre {}", names.join(", "))
            }
            Self::NotNormalized { context } => write!(f, "{context}: racional no normalizado"),
            Self::ObservedNotAdmitted { parameter } => {
                write!(
                    f,
                    "{parameter}: el valor observado no es del tipo declarado"
                )
            }
            Self::LiteralMismatch {
                parameter,
                occurrence,
                expected,
            } => write!(
                f,
                "{parameter}[{occurrence}]: la transformación del valor observado da {expected:?}, no el literal"
            ),
            Self::InvalidSpan {
                parameter,
                occurrence,
            } => {
                write!(f, "{parameter}[{occurrence}]: rango inválido")
            }
            Self::BoundWithoutEvidence {
                parameter,
                occurrence,
            } => {
                write!(f, "{parameter}[{occurrence}]: vinculada sin evidencia")
            }
            Self::ManualWithoutNote {
                parameter,
                occurrence,
            } => write!(
                f,
                "{parameter}[{occurrence}]: decisión manual sin evidencia `manual` que la registre"
            ),
            Self::BoundButFixed {
                parameter,
                occurrence,
            } => {
                write!(
                    f,
                    "{parameter}[{occurrence}]: vinculada, pero el parámetro es fijo"
                )
            }
            Self::OverlappingBindings { artifact } => {
                write!(f, "{artifact}: apariciones vinculadas solapadas")
            }
            Self::UnauthorizedWrite { step, path } => {
                write!(f, "{step}: escritura no permitida por el contrato: {path}")
            }
            Self::UnauthorizedRead { step, path } => {
                write!(f, "{step}: lectura no permitida por el contrato: {path}")
            }
            Self::MissingDependency {
                step,
                path,
                producer,
            } => {
                write!(
                    f,
                    "{step} lee {path}, que escribe {producer}, sin depender de él"
                )
            }
            Self::OutputNotAllowed { path } => {
                write!(f, "salida {path} fuera de las escrituras permitidas")
            }
            Self::OutputNeverWritten { path } => write!(f, "ningún paso escribe la salida {path}"),
            Self::ZeroRejectionCode => write!(f, "el código de rechazo debe ser distinto de 0"),
        }
    }
}

impl std::error::Error for ValidationError {}

/// Ruta relativa segura: no vacía, sin `/` inicial, sin `\` y sin componentes `..`.
fn is_relative_path(path: &str) -> bool {
    !path.is_empty()
        && !path.starts_with('/')
        && !path.contains('\\')
        && path.split('/').all(|c| !c.is_empty() && c != "..")
}

fn push_duplicates<'a>(
    kind: &'static str,
    ids: impl IntoIterator<Item = &'a str>,
    errors: &mut Vec<ValidationError>,
) {
    let mut seen = BTreeSet::new();
    for id in ids {
        if !seen.insert(id) {
            errors.push(ValidationError::Duplicate {
                kind,
                id: id.to_owned(),
            });
        }
    }
}

impl SkillProgram {
    /// Comprueba todas las invariantes de la IR.
    ///
    /// # Errors
    ///
    /// Devuelve **todos** los errores encontrados.
    pub fn validate(&self) -> Result<(), Vec<ValidationError>> {
        let mut errors = Vec::new();
        if self.ir_version != IR_VERSION {
            errors.push(ValidationError::UnsupportedVersion {
                found: self.ir_version,
            });
        }
        if self.skill_id.trim().is_empty() {
            errors.push(ValidationError::Empty { field: "skill_id" });
        }
        self.check_artifacts(&mut errors);
        self.check_parameters(&mut errors);
        self.check_steps(&mut errors);
        self.check_contract(&mut errors);
        self.check_environment(&mut errors);
        if errors.is_empty() {
            Ok(())
        } else {
            Err(errors)
        }
    }

    /// Los pasos en un orden que respeta las dependencias. Entre pasos independientes, orden alfabético del
    /// identificador: el resultado es determinista.
    ///
    /// Algoritmo de Kahn: se toma repetidamente un paso sin dependencias pendientes. Si quedan pasos y ninguno
    /// está libre, hay un ciclo.
    ///
    /// # Errors
    ///
    /// [`ValidationError::UnknownStep`] si una dependencia no existe y [`ValidationError::Cycle`] si hay un
    /// ciclo.
    pub fn execution_order(&self) -> Result<Vec<&ExecutionStep>, ValidationError> {
        let by_id: BTreeMap<&StepId, &ExecutionStep> =
            self.steps.iter().map(|s| (&s.id, s)).collect();
        let mut pending: BTreeMap<&StepId, usize> = BTreeMap::new();
        let mut dependents: BTreeMap<&StepId, Vec<&StepId>> = BTreeMap::new();
        for step in &self.steps {
            for dep in &step.depends_on {
                if !by_id.contains_key(dep) {
                    return Err(ValidationError::UnknownStep {
                        context: format!("depends_on de {}", step.id),
                        step: dep.clone(),
                    });
                }
                dependents.entry(dep).or_default().push(&step.id);
            }
            pending.insert(&step.id, step.depends_on.len());
        }
        let mut ready: BTreeSet<&StepId> = pending
            .iter()
            .filter(|(_, n)| **n == 0)
            .map(|(id, _)| *id)
            .collect();
        let mut order = Vec::with_capacity(self.steps.len());
        while let Some(id) = ready.pop_first() {
            order.push(by_id[id]);
            for next in dependents.get(id).into_iter().flatten() {
                // Todo paso está en `pending`; `if let` evita un `expect` (y un posible pánico).
                if let Some(n) = pending.get_mut(next) {
                    *n -= 1;
                    if *n == 0 {
                        ready.insert(next);
                    }
                }
            }
        }
        if order.len() < by_id.len() {
            let done: BTreeSet<&StepId> = order.iter().map(|s| &s.id).collect();
            let steps = by_id
                .keys()
                .filter(|id| !done.contains(*id))
                .map(|id| (*id).clone())
                .collect();
            return Err(ValidationError::Cycle { steps });
        }
        Ok(order)
    }

    fn artifact_ids(&self) -> BTreeSet<&ArtifactId> {
        self.artifacts.iter().map(|a| &a.id).collect()
    }

    fn check_artifacts(&self, errors: &mut Vec<ValidationError>) {
        if self.artifacts.is_empty() {
            errors.push(ValidationError::Empty { field: "artifacts" });
        }
        push_duplicates(
            "artefacto",
            self.artifacts.iter().map(|a| a.id.0.as_str()),
            errors,
        );
        for a in &self.artifacts {
            if !is_relative_path(&a.id.0) {
                errors.push(ValidationError::InvalidPath {
                    context: "artefacto".into(),
                    path: a.id.0.clone(),
                });
            }
            if !a.sha256.is_well_formed() {
                errors.push(ValidationError::MalformedDigest {
                    artifact: a.id.clone(),
                });
            }
            if a.origins.is_empty() {
                errors.push(ValidationError::MissingOrigin {
                    artifact: a.id.clone(),
                });
            }
        }
    }

    fn check_parameters(&self, errors: &mut Vec<ValidationError>) {
        use ValidationError as E;
        push_duplicates(
            "parámetro",
            self.parameters.iter().map(|p| p.name.0.as_str()),
            errors,
        );
        let artifacts = self.artifact_ids();
        let mut bound_spans: BTreeMap<&ArtifactId, Vec<(u32, u32)>> = BTreeMap::new();
        for p in &self.parameters {
            let name = &p.name;
            for (ctx, r) in rationals_of(p) {
                if !r.is_normalized() {
                    errors.push(E::NotNormalized {
                        context: format!("{name}: {ctx}"),
                    });
                }
            }
            if !p.ty.admits(&p.observed) {
                errors.push(E::ObservedNotAdmitted {
                    parameter: name.clone(),
                });
            }
            let fixed = matches!(p.exposure, Exposure::Fixed { .. });
            for (i, occ) in p.occurrences.iter().enumerate() {
                if !artifacts.contains(&occ.artifact) {
                    errors.push(E::UnknownArtifact {
                        context: format!("{name}[{i}]"),
                        artifact: occ.artifact.clone(),
                    });
                }
                if occ.span.start >= occ.span.end
                    || (occ.span.end - occ.span.start) as usize != occ.text.len()
                {
                    errors.push(E::InvalidSpan {
                        parameter: name.clone(),
                        occurrence: i,
                    });
                }
                if occ.decision.kind == RuleKind::Manual
                    && !occ
                        .evidence
                        .iter()
                        .any(|e| matches!(e, Evidence::Manual { .. }))
                {
                    errors.push(E::ManualWithoutNote {
                        parameter: name.clone(),
                        occurrence: i,
                    });
                }
                if occ.status != BindingStatus::Bound {
                    continue;
                }
                // Solo una aparición vinculada se sustituirá: debe estar justificada y ser coherente.
                if occ.evidence.is_empty() {
                    errors.push(E::BoundWithoutEvidence {
                        parameter: name.clone(),
                        occurrence: i,
                    });
                }
                if fixed {
                    errors.push(E::BoundButFixed {
                        parameter: name.clone(),
                        occurrence: i,
                    });
                }
                let expected = occ.transform.apply(&p.observed);
                if !expected
                    .as_ref()
                    .is_some_and(|v| v.same_value(&occ.literal))
                {
                    errors.push(E::LiteralMismatch {
                        parameter: name.clone(),
                        occurrence: i,
                        expected,
                    });
                }
                bound_spans
                    .entry(&occ.artifact)
                    .or_default()
                    .push((occ.span.start, occ.span.end));
            }
        }
        for (artifact, mut spans) in bound_spans {
            spans.sort_unstable();
            if spans.windows(2).any(|w| w[1].0 < w[0].1) {
                errors.push(E::OverlappingBindings {
                    artifact: artifact.clone(),
                });
            }
        }
    }

    fn check_steps(&self, errors: &mut Vec<ValidationError>) {
        use ValidationError as E;
        if self.steps.is_empty() {
            errors.push(E::Empty { field: "steps" });
        }
        push_duplicates("paso", self.steps.iter().map(|s| s.id.0.as_str()), errors);
        let artifacts = self.artifact_ids();
        for s in &self.steps {
            for a in std::iter::once(&s.run).chain(&s.imports) {
                if !artifacts.contains(a) {
                    errors.push(E::UnknownArtifact {
                        context: format!("paso {}", s.id),
                        artifact: a.clone(),
                    });
                }
            }
        }
        let order = match self.execution_order() {
            Ok(order) => order,
            Err(e) => {
                errors.push(e);
                return;
            }
        };
        // Ancestros de cada paso (dependencias transitivas), en orden topológico.
        let mut ancestors: BTreeMap<&StepId, BTreeSet<&StepId>> = BTreeMap::new();
        for s in &order {
            let mut set = BTreeSet::new();
            for d in &s.depends_on {
                set.insert(d);
                set.extend(ancestors[d].iter().copied());
            }
            ancestors.insert(&s.id, set);
        }
        let c = &self.contract;
        let in_scratch = |p: &str| c.scratch_dir.as_deref().is_some_and(|d| p.starts_with(d));
        let mut producers: BTreeMap<&str, &StepId> = BTreeMap::new();
        for s in &self.steps {
            for w in &s.writes {
                if !(c.allowed_writes.contains(w) || in_scratch(w)) {
                    errors.push(E::UnauthorizedWrite {
                        step: s.id.clone(),
                        path: w.clone(),
                    });
                }
                producers.entry(w).or_insert(&s.id);
            }
        }
        let inputs: BTreeSet<&str> = c.inputs.iter().map(|f| f.path.as_str()).collect();
        for s in &self.steps {
            for r in &s.reads {
                match producers.get(r.as_str()) {
                    Some(p) if *p != &s.id && !ancestors[&s.id].contains(p) => {
                        errors.push(E::MissingDependency {
                            step: s.id.clone(),
                            path: r.clone(),
                            producer: (*p).clone(),
                        });
                    }
                    Some(_) => {}
                    None if c.allowed_reads.contains(r) || inputs.contains(r.as_str()) => {}
                    None => errors.push(E::UnauthorizedRead {
                        step: s.id.clone(),
                        path: r.clone(),
                    }),
                }
            }
        }
    }

    fn check_contract(&self, errors: &mut Vec<ValidationError>) {
        use ValidationError as E;
        let c = &self.contract;
        if c.rejection_exit_code == 0 {
            errors.push(E::ZeroRejectionCode);
        }
        for (ctx, path) in c
            .inputs
            .iter()
            .chain(&c.outputs)
            .map(|f| ("contrato: fichero", &f.path))
            .chain(
                c.allowed_writes
                    .iter()
                    .map(|p| ("contrato: allowed_writes", p)),
            )
        {
            if !is_relative_path(path) {
                errors.push(E::InvalidPath {
                    context: ctx.into(),
                    path: path.clone(),
                });
            }
        }
        if let Some(dir) = &c.scratch_dir {
            if !dir.starts_with('/') || !dir.ends_with('/') {
                errors.push(E::InvalidPath {
                    context: "contrato: scratch_dir".into(),
                    path: dir.clone(),
                });
            }
        }
        let written: BTreeSet<&str> = self
            .steps
            .iter()
            .flat_map(|s| &s.writes)
            .map(String::as_str)
            .collect();
        for out in &c.outputs {
            if !c.allowed_writes.contains(&out.path) {
                errors.push(E::OutputNotAllowed {
                    path: out.path.clone(),
                });
            }
            if !written.contains(out.path.as_str()) {
                errors.push(E::OutputNeverWritten {
                    path: out.path.clone(),
                });
            }
        }
        let steps: BTreeSet<&StepId> = self.steps.iter().map(|s| &s.id).collect();
        let conditions = c.preconditions.iter().chain(&c.postconditions);
        push_duplicates(
            "condición",
            conditions.clone().map(|x| x.id.as_str()),
            errors,
        );
        for cond in conditions {
            if let super::Enforcement::RuntimeCheck { step } = &cond.enforcement {
                if !steps.contains(step) {
                    errors.push(E::UnknownStep {
                        context: format!("condición {}", cond.id),
                        step: step.clone(),
                    });
                }
            }
        }
    }

    fn check_environment(&self, errors: &mut Vec<ValidationError>) {
        let env = &self.environment;
        if !env.workdir.starts_with('/') {
            errors.push(ValidationError::InvalidPath {
                context: "entorno: workdir".into(),
                path: env.workdir.clone(),
            });
        }
        if env.interpreter.version.trim().is_empty() {
            errors.push(ValidationError::Empty {
                field: "environment.interpreter.version",
            });
        }
        // Nombres de paquete sin distinguir mayúsculas, guiones ni subrayados (como PEP 503).
        let names: Vec<String> = env
            .packages
            .iter()
            .map(|p| p.name.to_lowercase().replace('_', "-"))
            .collect();
        push_duplicates("paquete", names.iter().map(String::as_str), errors);
        if env.packages.iter().any(|p| p.version.trim().is_empty()) {
            errors.push(ValidationError::Empty {
                field: "environment.packages[].version",
            });
        }
    }
}

/// Todos los racionales de un parámetro, con su contexto (para comprobar que están normalizados).
fn rationals_of(p: &super::Parameter) -> Vec<(String, super::Rational)> {
    use super::{ParamType, Transform};
    let mut out = Vec::new();
    let mut value = |ctx: String, v: &ParamValue| {
        if let ParamValue::Number(r) = v {
            out.push((ctx, *r));
        }
    };
    value("observed".into(), &p.observed);
    for (i, o) in p.occurrences.iter().enumerate() {
        value(format!("occurrences[{i}].literal"), &o.literal);
    }
    if let ParamType::Number { min, max } = &p.ty {
        out.extend(min.iter().map(|r| ("ty.min".to_owned(), *r)));
        out.extend(max.iter().map(|r| ("ty.max".to_owned(), *r)));
    }
    for (i, o) in p.occurrences.iter().enumerate() {
        if let Transform::Affine { scale, offset } = &o.transform {
            out.push((format!("occurrences[{i}].scale"), *scale));
            out.push((format!("occurrences[{i}].offset"), *offset));
        }
    }
    out
}
