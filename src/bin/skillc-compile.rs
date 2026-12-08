//! `skillc-compile`: el compilador experimental de E1.C1.05, en dos fases separadas por la ejecución aislada.
//!
//! ```text
//! skillc-compile analyze <entrada> <salida>   # 05.01–05.03 y plan de 05.04
//! (el ejecutor del anfitrión cumple <salida>/plan.json y deja <salida>/runs/)
//! skillc-compile select  <entrada> <salida>   # 05.04 (comprobaciones), 05.05 y 05.06
//! ```
//!
//! `<entrada>` contiene **solo**: `task.md` (sin cabecera), `config.json`, `candidates.json`, `data/*.json` (datos
//! visibles), `skills/*/SKILL.md` (si la variante los incluye) y `programs/<unidad>/<fichero>`. Se monta en solo
//! lectura; el oráculo, los verificadores y los casos reservados no están en el contenedor.

use std::collections::BTreeMap;
use std::error::Error;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, ExitCode};
use std::time::Instant;

use serde::Serialize;
use serde::de::DeserializeOwned;
use serde_json::{Value, json};

use skillc::compiler::checks::{self, CandidateChecks, Context, Outcome, RunResult, Status};
use skillc::compiler::facts::FileFacts;
use skillc::compiler::plan::{self, OBSERVED, Plan};
use skillc::compiler::select::{self, Selection};
use skillc::compiler::{
    Analysis, Candidate, CandidateAnalysis, Config, Logged, binding, emit, knowledge, property,
    request, schema, sha256, transform,
};
use skillc::program::RuleKind;

type Res<T> = Result<T, Box<dyn Error>>;

/// Versión del compilador. 1.0: E1.C1.05 (`d396a16`). 1.1: E1.C1.06, `request.json` incluye el texto fijo de la
/// petición (`fixed_text`) y el informe separa `verified` completo de `verified` con comprobaciones omitidas. Las
/// reglas, las comprobaciones y la selección no cambian.
const COMPILER_VERSION: &str = "e1.c1-1.1";

/// Cómo debe coincidir una petición nueva con `request.json` (lo aplica el runtime).
const MATCHING_RULE: &str = "narrativa: `template` (cada {{nombre}} es un número sin signo); resto de la \
                             petición: `fixed_text` literal; ambos tras normalizar los espacios";

fn read_text(path: &Path) -> Res<String> {
    fs::read_to_string(path).map_err(|e| format!("{}: {e}", path.display()).into())
}

fn read_json<T: DeserializeOwned>(path: &Path) -> Res<T> {
    serde_json::from_str(&read_text(path)?).map_err(|e| format!("{}: {e}", path.display()).into())
}

fn write_json<T: Serialize>(path: &Path, value: &T) -> Res<()> {
    if let Some(dir) = path.parent() {
        fs::create_dir_all(dir)?;
    }
    fs::write(path, serde_json::to_string_pretty(value)?)?;
    Ok(())
}

fn write_bytes(path: &Path, bytes: &[u8]) -> Res<()> {
    if let Some(dir) = path.parent() {
        fs::create_dir_all(dir)?;
    }
    fs::write(path, bytes)?;
    Ok(())
}

/// Nombres de los elementos de un directorio (ordenados); vacío si no existe.
fn list_dir(dir: &Path) -> Res<Vec<String>> {
    if !dir.is_dir() {
        return Ok(vec![]);
    }
    let mut out: Vec<String> = fs::read_dir(dir)?
        .filter_map(Result::ok)
        .map(|e| e.file_name().to_string_lossy().into_owned())
        .collect();
    out.sort();
    Ok(out)
}

fn is_json(name: &str) -> bool {
    Path::new(name)
        .extension()
        .is_some_and(|e| e.eq_ignore_ascii_case("json"))
}

/// Quita una cabecera YAML (`---` … `---`), por si la entrada la conservara.
fn strip_frontmatter(text: &str) -> &str {
    text.strip_prefix("---\n")
        .and_then(|rest| rest.split_once("\n---\n"))
        .map_or(text, |(_, body)| body)
}

/// Hechos de un fichero de Python (frontend `pyfacts.py`, en el mismo contenedor).
fn python_facts(path: &Path) -> Res<FileFacts> {
    let python = std::env::var("SKILLC_PYTHON").unwrap_or_else(|_| "python3".to_owned());
    let script =
        std::env::var("SKILLC_PYFACTS").unwrap_or_else(|_| "/opt/skillc/pyfacts.py".to_owned());
    let out = Command::new(python)
        .arg("-I")
        .arg(script)
        .arg(path)
        .output()?;
    if !out.status.success() {
        return Err(format!(
            "pyfacts {}: {}",
            path.display(),
            String::from_utf8_lossy(&out.stderr)
        )
        .into());
    }
    Ok(serde_json::from_slice(&out.stdout)?)
}

#[expect(
    clippy::too_many_lines,
    reason = "las subfases 05.01–05.04 (a) en orden, con su E/S"
)]
fn analyze(input: &Path, output: &Path) -> Res<()> {
    let t0 = Instant::now();
    let config: Config = read_json(&input.join("config.json"))?;
    let candidates: Vec<Candidate> = read_json(&input.join("candidates.json"))?;
    let task_raw = read_text(&input.join("task.md"))?;
    let body = strip_frontmatter(&task_raw);
    let mut log = Vec::new();

    // 05.01 — petición.
    let req = request::analyze(body);
    for s in &req.slots {
        log.push(Logged::new(
            "request.number",
            RuleKind::Generic,
            format!(
                "`{}` = {} (porcentaje: {}) en «{}»",
                s.name, s.number_text, s.percent, s.excerpt
            ),
        ));
    }
    let data_files: Vec<String> = list_dir(&input.join("data"))?
        .into_iter()
        .filter(|f| is_json(f))
        .collect();
    let outputs = schema::output_files(&req.narrative, &data_files);
    log.push(Logged::new(
        "contract.output_files",
        RuleKind::Generic,
        format!("salidas {outputs:?}; entradas {data_files:?}"),
    ));
    let example = schema::example_from_task(body);

    // Conocimiento citado (heurística de la tarea).
    let mut skills = Vec::new();
    for name in list_dir(&input.join("skills"))? {
        let p = input.join("skills").join(&name).join("SKILL.md");
        if p.is_file() {
            skills.push((format!("skills/{name}/SKILL.md"), read_text(&p)?));
        }
    }
    let know = knowledge::gather(body, &skills);
    for c in &know.citations {
        log.push(Logged::new(
            &format!("knowledge.{}", c.id),
            RuleKind::TaskHeuristic,
            format!("{}:{} «{}» → {}", c.source, c.line, c.quote, c.justifies),
        ));
    }
    for m in &know.missing {
        log.push(Logged::new(
            &format!("knowledge.{m}"),
            RuleKind::TaskHeuristic,
            "cita no encontrada: desactivada",
        ));
    }

    // 05.02–05.03 — vinculación y transformación de cada candidato.
    let mut per_candidate = Vec::new();
    for cand in &candidates {
        let dir = input.join("programs").join(&cand.unit);
        let mut extra_reasons = Vec::new();
        let mut files = Vec::new();
        let mut sources = BTreeMap::new();
        for f in &cand.files {
            let bytes = fs::read(dir.join(&f.file))?;
            if sha256::hex(&bytes) != f.sha256 {
                extra_reasons.push(format!("{}: SHA-256 distinto del registrado", f.file));
            }
            write_bytes(
                &output
                    .join("code")
                    .join(&cand.unit)
                    .join("original")
                    .join(&f.file),
                &bytes,
            )?;
            let facts = python_facts(&dir.join(&f.file))?;
            if let Some(e) = &facts.parse_error {
                extra_reasons.push(format!("{}: no se puede analizar ({e})", f.file));
            }
            write_json(
                &output
                    .join("analysis")
                    .join("facts")
                    .join(&cand.unit)
                    .join(format!("{}.json", f.file)),
                &facts,
            )?;
            sources.insert(
                f.file.clone(),
                String::from_utf8(bytes).map_err(|e| format!("{}: {e}", f.file))?,
            );
            files.push((f.file.clone(), facts));
        }
        let mut bind = binding::bind(&req, &files);
        let mut edits = Vec::new();
        let mut compiled = Vec::new();
        if bind.parameterizable && extra_reasons.is_empty() {
            for (file, facts) in &files {
                let source = &sources[file];
                let text = match transform::transform_file(file, source, facts, &bind.parameters) {
                    Ok(Some((text, e))) => {
                        compiled.push((file.clone(), sha256::hex(text.as_bytes())));
                        edits.extend(e);
                        text
                    }
                    Ok(None) => source.clone(),
                    Err(e) => {
                        extra_reasons.push(format!("transformación: {e}"));
                        break;
                    }
                };
                write_bytes(
                    &output
                        .join("code")
                        .join(&cand.unit)
                        .join("compiled")
                        .join(file),
                    text.as_bytes(),
                )?;
            }
        }
        if !extra_reasons.is_empty() {
            bind.parameterizable = false;
            bind.reasons.extend(extra_reasons);
            edits.clear();
            compiled.clear();
        }
        per_candidate.push(CandidateAnalysis {
            unit: cand.unit.clone(),
            binding: bind,
            edits,
            compiled,
        });
    }

    // 05.04 (a) — propiedades, variantes de entrada y plan.
    let (properties, data) = match data_files.as_slice() {
        [single] => {
            let data: Value = read_json(&input.join("data").join(single))?;
            (
                property::marginal_price_properties(&know, &data, single, config.seed),
                data,
            )
        }
        _ => (vec![], Value::Null),
    };
    for p in &properties {
        log.push(Logged::new(
            &format!("property.{}", p.id),
            RuleKind::TaskHeuristic,
            format!(
                "activada: ε = ±{:?}, {} objetivo(s), semilla {}",
                p.magnitudes,
                p.objectives.len(),
                config.seed
            ),
        ));
    }
    let prop_inputs = plan::property_inputs(&properties, &data);
    if let [single] = data_files.as_slice() {
        write_bytes(
            &output.join("inputs").join(format!("{OBSERVED}.json")),
            &fs::read(input.join("data").join(single))?,
        )?;
    }
    for (variant, value) in &prop_inputs {
        write_json(
            &output.join("inputs").join(format!("{}.json", variant.name)),
            value,
        )?;
    }
    let sensitivity = plan::sensitivity_variants(&req, &know, &data, &mut log);
    let units: Vec<String> = per_candidate
        .iter()
        .filter(|a| a.binding.parameterizable)
        .map(|a| a.unit.clone())
        .collect();
    let inputs: Vec<_> = prop_inputs.into_iter().map(|(v, _)| v).collect();
    let primary_data = data_files.first().cloned().unwrap_or_default();
    let the_plan = plan::build(
        &units,
        &req,
        &sensitivity,
        &inputs,
        &primary_data,
        config.run_timeout_s,
    );
    write_json(&output.join("plan.json"), &the_plan)?;
    let analysis = Analysis {
        config,
        data_files,
        outputs,
        template: req.template(),
        request: req,
        example,
        knowledge: know,
        properties,
        log,
        candidates: per_candidate,
        seconds: t0.elapsed().as_secs_f64(),
    };
    write_json(&output.join("analysis.json"), &analysis)?;
    eprintln!(
        "analyze: {} candidatos, {} parametrizables, {} ejecuciones planificadas ({:.1} s)",
        analysis.candidates.len(),
        units.len(),
        the_plan.runs.len(),
        analysis.seconds
    );
    Ok(())
}

#[expect(
    clippy::too_many_lines,
    reason = "las subfases 05.04 (b)–05.06 en orden, con su E/S"
)]
fn select_phase(input: &Path, output: &Path) -> Res<()> {
    let t0 = Instant::now();
    let analysis: Analysis = read_json(&output.join("analysis.json"))?;
    let the_plan: Plan = read_json(&output.join("plan.json"))?;
    let candidates: Vec<Candidate> = read_json(&input.join("candidates.json"))?;
    // v1.1: el texto de la petición posterior a la narrativa (contrato de salida) es fijo; el runtime lo exige.
    let task_raw = read_text(&input.join("task.md"))?;
    let body = strip_frontmatter(&task_raw);
    let fixed_text = body
        .strip_prefix(analysis.request.narrative.as_str())
        .ok_or("la narrativa analizada no es el principio de task.md")?
        .to_owned();
    let data: Value = match analysis.data_files.as_slice() {
        [single] => read_json(&input.join("data").join(single))?,
        _ => Value::Null,
    };
    // Resultados de las ejecuciones.
    let runs_dir = output.join("runs");
    let main_output = analysis.outputs.iter().find(|o| is_json(o)).cloned();
    let mut results: BTreeMap<String, RunResult> = BTreeMap::new();
    let mut reports: BTreeMap<String, Value> = BTreeMap::new();
    for spec in &the_plan.runs {
        let p = runs_dir.join(format!("{}.json", spec.id));
        if p.is_file() {
            results.insert(spec.id.clone(), read_json(&p)?);
        }
        if let Some(out) = &main_output {
            let rp = runs_dir.join(&spec.id).join(out);
            if rp.is_file() {
                if let Ok(v) = serde_json::from_str::<Value>(&read_text(&rp)?) {
                    reports.insert(spec.id.clone(), v);
                }
            }
        }
    }
    let ctx = Context {
        plan: &the_plan,
        outputs: &analysis.outputs,
        example: analysis.example.as_ref(),
        properties: &analysis.properties,
        data: &data,
        results: &results,
        reports: &reports,
    };
    let cand_of = |unit: &str| candidates.iter().find(|c| c.unit == unit);
    let r0_of = |unit: &str| results.get(&format!("{unit}__R0"));
    let mut all_checks: Vec<CandidateChecks> = Vec::new();
    for a in &analysis.candidates {
        let Some(cand) = cand_of(&a.unit) else {
            continue;
        };
        let k1 = if a.binding.parameterizable {
            vec![]
        } else {
            a.binding.reasons.clone()
        };
        let k2 = if k1.is_empty() {
            let prog = emit::program(
                &analysis.config,
                cand,
                &a.binding.parameters,
                &analysis.data_files,
                &analysis.outputs,
                r0_of(&a.unit),
                vec![],
            );
            emit::validation_errors(&prog)
        } else {
            vec![]
        };
        all_checks.push(checks::check_candidate(&a.unit, &k1, &k2, &ctx));
    }
    let r1_reports: BTreeMap<String, Value> = all_checks
        .iter()
        .filter_map(|c| {
            reports
                .get(&format!("{}__R1", c.unit))
                .map(|r| (c.unit.clone(), r.clone()))
        })
        .collect();
    let selection = select::select(&all_checks, &r1_reports);
    write_json(&output.join("checks.json"), &all_checks)?;
    write_json(&output.join("selection.json"), &selection)?;

    // 05.06 — emisión del artefacto elegido.
    if let Selection::Selected { unit, .. } = &selection {
        let a = analysis
            .candidates
            .iter()
            .find(|a| &a.unit == unit)
            .ok_or("unidad elegida sin análisis")?;
        let cand = cand_of(unit).ok_or("unidad elegida sin candidato")?;
        let checks = all_checks
            .iter()
            .find(|c| &c.unit == unit)
            .ok_or("unidad elegida sin comprobaciones")?;
        let prog = emit::program(
            &analysis.config,
            cand,
            &a.binding.parameters,
            &analysis.data_files,
            &analysis.outputs,
            r0_of(unit),
            emit::postconditions(checks),
        );
        let errors = emit::validation_errors(&prog);
        if !errors.is_empty() {
            return Err(format!("la IR elegida no valida: {errors:?}").into());
        }
        let dir = output.join("compiled");
        write_json(&dir.join("program.json"), &prog)?;
        let mut build_files = Vec::new();
        for f in &cand.files {
            let bytes = fs::read(
                output
                    .join("code")
                    .join(unit)
                    .join("compiled")
                    .join(&f.file),
            )?;
            write_bytes(&dir.join("code").join(&f.file), &bytes)?;
            build_files.push(json!({
                "file": f.file,
                "source_sha256": f.sha256,
                "compiled_sha256": sha256::hex(&bytes),
                "edits": a.edits.iter().filter(|e| e.file == f.file).collect::<Vec<_>>(),
            }));
        }
        write_json(
            &dir.join("build.json"),
            &json!({
                "compiler_version": COMPILER_VERSION,
                "unit": unit,
                "prelude": transform::PRELUDE,
                "files": build_files,
            }),
        )?;
        write_json(
            &dir.join("request.json"),
            &json!({
                "compiler_version": COMPILER_VERSION,
                "matching": MATCHING_RULE,
                "template": analysis.template,
                "fixed_text": fixed_text,
                "slots": analysis.request.slots,
                "outputs": analysis.outputs,
                "data_files": analysis.data_files,
            }),
        )?;
    }

    // Informe de la compilación.
    let count = |s: Status| all_checks.iter().filter(|c| c.status == s).count();
    let mut per_check: BTreeMap<String, BTreeMap<&str, usize>> = BTreeMap::new();
    for c in all_checks.iter().flat_map(|c| &c.checks) {
        let key = match c.outcome {
            Outcome::Pass => "pass",
            Outcome::Fail => "fail",
            Outcome::Skipped => "skipped",
        };
        *per_check
            .entry(c.id.clone())
            .or_default()
            .entry(key)
            .or_default() += 1;
    }
    let mut rules: BTreeMap<String, usize> = BTreeMap::new();
    for l in &analysis.log {
        *rules.entry(format!("{:?}", l.kind)).or_default() += 1;
    }
    for e in analysis.candidates.iter().flat_map(|a| &a.edits) {
        *rules.entry(format!("edit:{}", e.rule)).or_default() += 1;
    }
    let run_seconds: f64 = results.values().map(|r| r.seconds).sum();
    let report = json!({
        "compiler_version": COMPILER_VERSION,
        "variant": analysis.config.variant,
        "candidates": all_checks.len(),
        // `verified` admite comprobaciones `skipped`: se separan las verificadas por completo.
        "verified_complete": all_checks.iter().filter(|c| c.status == Status::Verified
            && c.checks.iter().all(|k| k.outcome != Outcome::Skipped)).count(),
        "verified_with_skipped_checks": all_checks.iter().filter(|c| c.status == Status::Verified
            && c.checks.iter().any(|k| k.outcome == Outcome::Skipped)).count(),
        "parameterizable": all_checks.len() - count(Status::NotParameterizable),
        "verified": count(Status::Verified),
        "invalid": count(Status::Invalid),
        "not_parameterizable": count(Status::NotParameterizable),
        "checks": per_check,
        "statuses": all_checks.iter().map(|c| (c.unit.clone(), c.status)).collect::<BTreeMap<_, _>>(),
        "selection": selection,
        "properties": analysis.properties.iter().map(|p| &p.id).collect::<Vec<_>>(),
        "knowledge_missing": analysis.knowledge.missing,
        "rules": rules,
        "manual_interventions": 0,
        "cost": {
            "llm_tokens": 0,
            "llm_usd": 0.0,
            "analyze_seconds": analysis.seconds,
            "select_seconds": t0.elapsed().as_secs_f64(),
            "runs_planned": the_plan.runs.len(),
            "runs_with_result": results.len(),
            "run_seconds_total": run_seconds,
        },
    });
    write_json(&output.join("compile_report.json"), &report)?;
    eprintln!("select: {}", serde_json::to_string(&selection)?);
    Ok(())
}

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().collect();
    let run = match args.as_slice() {
        [_, cmd, i, o] if cmd == "analyze" => analyze(&PathBuf::from(i), &PathBuf::from(o)),
        [_, cmd, i, o] if cmd == "select" => select_phase(&PathBuf::from(i), &PathBuf::from(o)),
        _ => Err("uso: skillc-compile (analyze|select) <entrada> <salida>".into()),
    };
    match run {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("error: {e}");
            ExitCode::FAILURE
        }
    }
}
