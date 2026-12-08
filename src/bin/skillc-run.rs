//! `skillc-run`: ejecuta una habilidad compilada y congelada sobre una petición nueva, sin LLM.
//!
//! ```text
//! skillc-run --artifact <paquete> --input network.json=<ruta> --out <dir>
//!            (--request <fichero.txt> | --param bus_1=1979 --param bus_2=661 --param percent=10)
//!            [--timeout <s>] [--expect-manifest <sha256>] [--work <dir>] [--keep-work]
//! ```
//!
//! Códigos de salida: 0 completada; 2 petición o entrada rechazada (no se ejecutó nada); 3 artefacto o entorno
//! rechazado (no se ejecutó nada); 4 el programa falló, rechazó o agotó el tiempo; 5 efectos fuera del contrato.
//! Siempre escribe `<out>/run.json`; las salidas solo se entregan si la ejecución se completa.

use std::collections::BTreeMap;
use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::{Command, ExitCode, Stdio};
use std::thread;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use serde_json::{Value, json};

use skillc::compiler::plan::param_json;
use skillc::compiler::sha256;
use skillc::program::FileFormat;
use skillc::runtime::bundle::Bundle;
use skillc::runtime::effects::{self, Snapshot};
use skillc::runtime::request::{self, Rejection};
use skillc::runtime::{
    ConditionReport, RUNTIME_VERSION, RunRecord, STEP_WRAPPER, Status, StepRun, Verification,
    inherited_conditions, parse_resources, tail,
};

#[derive(Debug, Default)]
struct Args {
    artifact: PathBuf,
    inputs: Vec<(String, PathBuf)>,
    request: Option<PathBuf>,
    params: Vec<(String, String)>,
    out: PathBuf,
    timeout_s: u64,
    expect_manifest: Option<String>,
    work: Option<PathBuf>,
    keep_work: bool,
}

const USAGE: &str = "uso: skillc-run --artifact <dir> --input <nombre>=<ruta> --out <dir> \
                     (--request <fichero> | --param <nombre>=<valor>...) [--timeout <s>] \
                     [--expect-manifest <sha256>] [--work <dir>] [--keep-work]";

fn parse_args() -> Result<Args, String> {
    let mut a = Args {
        timeout_s: 600,
        ..Args::default()
    };
    let mut it = std::env::args().skip(1);
    let pair = |s: String| -> Result<(String, String), String> {
        s.split_once('=')
            .map(|(k, v)| (k.to_owned(), v.to_owned()))
            .ok_or(format!("se esperaba nombre=valor: {s}"))
    };
    while let Some(flag) = it.next() {
        let mut value = || it.next().ok_or(format!("falta el valor de {flag}"));
        match flag.as_str() {
            "--artifact" => a.artifact = value()?.into(),
            "--input" => {
                let (k, v) = pair(value()?)?;
                a.inputs.push((k, v.into()));
            }
            "--request" => a.request = Some(value()?.into()),
            "--param" => a.params.push(pair(value()?)?),
            "--out" => a.out = value()?.into(),
            "--timeout" => {
                a.timeout_s = value()?
                    .parse()
                    .map_err(|_| "--timeout: segundos enteros")?;
            }
            "--expect-manifest" => a.expect_manifest = Some(value()?),
            "--work" => a.work = Some(value()?.into()),
            "--keep-work" => a.keep_work = true,
            _ => return Err(format!("opción desconocida {flag}\n{USAGE}")),
        }
    }
    if a.artifact.as_os_str().is_empty() || a.out.as_os_str().is_empty() {
        return Err(USAGE.to_owned());
    }
    if a.request.is_some() != a.params.is_empty() {
        return Err(format!(
            "usa --request o --param, no ambos ni ninguno\n{USAGE}"
        ));
    }
    Ok(a)
}

fn snapshot(dir: &Path) -> Snapshot {
    fn walk(root: &Path, dir: &Path, out: &mut Snapshot) {
        let Ok(entries) = fs::read_dir(dir) else {
            return;
        };
        for e in entries.flatten() {
            let p = e.path();
            if p.is_dir() {
                walk(root, &p, out);
            } else if let (Ok(rel), Ok(bytes)) = (p.strip_prefix(root), fs::read(&p)) {
                let key = rel
                    .components()
                    .map(|c| c.as_os_str().to_string_lossy())
                    .collect::<Vec<_>>()
                    .join("/");
                out.insert(key, sha256::hex(&bytes));
            }
        }
    }
    let mut out = Snapshot::new();
    walk(dir, dir, &mut out);
    out
}

/// Ejecuta un comando con tiempo máximo. Si se agota, mata el contenedor `name`.
fn run_with_timeout(
    cmd: &mut Command,
    name: &str,
    timeout: Duration,
) -> (Option<i32>, bool, String, String, f64) {
    let t0 = Instant::now();
    let Ok(mut child) = cmd.stdout(Stdio::piped()).stderr(Stdio::piped()).spawn() else {
        return (
            None,
            false,
            String::new(),
            "no se pudo lanzar docker".to_owned(),
            0.0,
        );
    };
    let reader = |mut r: Box<dyn Read + Send>| {
        thread::spawn(move || {
            let mut s = Vec::new();
            let _ = r.read_to_end(&mut s);
            String::from_utf8_lossy(&s).into_owned()
        })
    };
    let out = child.stdout.take().map(|s| reader(Box::new(s)));
    let err = child.stderr.take().map(|s| reader(Box::new(s)));
    let mut timed_out = false;
    let status = loop {
        match child.try_wait() {
            Ok(Some(s)) => break s.code(),
            Ok(None) if t0.elapsed() >= timeout => {
                timed_out = true;
                let _ = Command::new("docker").args(["kill", name]).output();
                break child.wait().ok().and_then(|s| s.code());
            }
            Ok(None) => thread::sleep(Duration::from_millis(50)),
            Err(_) => break None,
        }
    };
    let collect =
        |h: Option<thread::JoinHandle<String>>| h.and_then(|h| h.join().ok()).unwrap_or_default();
    (
        status,
        timed_out,
        collect(out),
        collect(err),
        t0.elapsed().as_secs_f64(),
    )
}

fn docker_output(args: &[&str]) -> Option<String> {
    let o = Command::new("docker").args(args).output().ok()?;
    o.status
        .success()
        .then(|| String::from_utf8_lossy(&o.stdout).trim().to_owned())
}

/// R4: la imagen, el intérprete y los paquetes son los fijados en la IR y en el manifiesto.
fn probe_environment(bundle: &Bundle) -> (bool, Value) {
    let env = &bundle.program.environment;
    let expected_id = bundle
        .manifest
        .pointer("/runtime_image/id")
        .and_then(Value::as_str)
        .unwrap_or("");
    let id = docker_output(&["image", "inspect", "-f", "{{.Id}}", &env.base_image]);
    let probe = "import json, platform, importlib.metadata as m; print(json.dumps({'python': \
                 platform.python_version(), 'packages': {d.metadata['Name'].lower().replace('_', '-'): d.version \
                 for d in m.distributions()}}))";
    let found: Value = docker_output(&[
        "run",
        "--rm",
        "--network",
        "none",
        "--read-only",
        &env.base_image,
        "python3",
        "-c",
        probe,
    ])
    .and_then(|s| serde_json::from_str(&s).ok())
    .unwrap_or(Value::Null);
    let mut problems = Vec::new();
    if id.as_deref() != Some(expected_id) {
        problems.push(format!("imagen {id:?} ≠ fijada {expected_id}"));
    }
    if found.get("python").and_then(Value::as_str) != Some(env.interpreter.version.as_str()) {
        problems.push(format!(
            "python {:?} ≠ {}",
            found.get("python"),
            env.interpreter.version
        ));
    }
    for p in &env.packages {
        let key = p.name.to_lowercase().replace('_', "-");
        if found
            .pointer(&format!("/packages/{key}"))
            .and_then(Value::as_str)
            != Some(p.version.as_str())
        {
            problems.push(format!(
                "{} {} no instalado en esa versión",
                p.name, p.version
            ));
        }
    }
    let ok = problems.is_empty();
    (
        ok,
        json!({
            "image": env.base_image, "image_id": id, "python": found.get("python"),
            "pinned_packages": env.packages.len(), "problems": problems,
            "isolation": ["--network none", "--read-only", "--tmpfs /tmp", "--cpus 1", "--memory 4g",
                          "--pids-limit 256", "--cap-drop ALL", "--security-opt no-new-privileges"],
        }),
    )
}

struct Run {
    record: RunRecord,
    t0: Instant,
}

impl Run {
    fn finish(mut self, status: Status, detail: Option<String>, out: &Path) -> ExitCode {
        self.record.status = status;
        self.record.detail = detail;
        let exec: f64 = self.record.steps.iter().map(|s| s.wall_seconds).sum();
        let cpu: f64 = self.record.steps.iter().filter_map(|s| s.cpu_seconds).sum();
        let mem = self
            .record
            .steps
            .iter()
            .filter_map(|s| s.memory_peak_bytes)
            .max();
        self.record.metrics = json!({
            "llm_tokens": 0, "llm_usd": 0.0,
            "total_wall_seconds": self.t0.elapsed().as_secs_f64(),
            "execution_wall_seconds": exec,
            "preparation_wall_seconds": self.t0.elapsed().as_secs_f64() - exec,
            "cpu_seconds": cpu, "memory_peak_bytes": mem,
        });
        let _ = fs::create_dir_all(out);
        let text = serde_json::to_string_pretty(&self.record).unwrap_or_default();
        if let Err(e) = fs::write(out.join("run.json"), text) {
            eprintln!("no se pudo escribir run.json: {e}");
        }
        eprintln!(
            "skillc-run: {status:?}{}",
            self.record
                .detail
                .as_ref()
                .map(|d| format!(" — {d}"))
                .unwrap_or_default()
        );
        ExitCode::from(status.exit_code())
    }
}

#[expect(
    clippy::too_many_lines,
    reason = "R1–R8 en orden, cada uno con su salida temprana"
)]
fn main() -> ExitCode {
    let args = match parse_args() {
        Ok(a) => a,
        Err(e) => {
            eprintln!("{e}");
            return ExitCode::from(64);
        }
    };
    let t0 = Instant::now();
    // R1: carga.
    let bundle = match Bundle::load(&args.artifact) {
        Ok(b) => b,
        Err(e) => {
            eprintln!("artefacto ilegible: {e}");
            return ExitCode::from(Status::RefusedArtifact.exit_code());
        }
    };
    let clusters: Vec<usize> = bundle
        .selection
        .get("clusters")
        .and_then(Value::as_array)
        .map(|c| {
            c.iter()
                .map(|x| x["members"].as_array().map_or(0, Vec::len))
                .collect()
        })
        .unwrap_or_default();
    let chosen = bundle
        .selection
        .get("clusters")
        .and_then(Value::as_array)
        .and_then(|c| {
            c.iter().find(|x| {
                x["members"].as_array().is_some_and(|m| {
                    m.iter()
                        .any(|u| u.as_str() == Some(bundle.build.unit.as_str()))
                })
            })
        })
        .and_then(|x| x["members"].as_array())
        .map_or(0, Vec::len);
    let warning = bundle.underdetermined().then(|| {
        format!(
            "selección INDETERMINADA al compilar: {} candidatos verificados forman {} grupos de salidas \
             incompatibles {clusters:?}; este programa es del grupo más numeroso ({chosen} de {}), elegido por el \
             criterio prerregistrado, no porque la petición lo determine. Otros programas igual de verificados \
             darían otro resultado.",
            clusters.iter().sum::<usize>(),
            clusters.len(),
            clusters.iter().sum::<usize>()
        )
    });
    if let Some(w) = &warning {
        eprintln!("AVISO: {w}");
    }
    let mut run = Run {
        t0,
        record: RunRecord {
            runtime_version: RUNTIME_VERSION.to_owned(),
            status: Status::Rejected,
            detail: None,
            artifact: json!({
                "skill_id": bundle.program.skill_id,
                "selected_unit": bundle.build.unit,
                "compiler_version": bundle.build.compiler_version,
                "manifest_sha256": bundle.manifest_sha256,
                "underdetermined": bundle.underdetermined(),
                "cluster_sizes": clusters,
                "warning": warning,
            }),
            integrity: vec![],
            request_mode: if args.request.is_some() {
                "text"
            } else {
                "structured"
            }
            .to_owned(),
            request_sha256: None,
            rejection: None,
            parameters: BTreeMap::new(),
            inputs: BTreeMap::new(),
            environment: Value::Null,
            steps: vec![],
            effects: None,
            outputs_delivered: vec![],
            conditions: inherited_conditions(&bundle.program),
            metrics: Value::Null,
        },
    };
    // R2: integridad.
    run.record.integrity = bundle.verify(args.expect_manifest.as_deref());
    if let Some(bad) = run.record.integrity.iter().find(|c| !c.pass) {
        let d = format!("integridad: {} — {:?}", bad.id, bad.details);
        return run.finish(Status::RefusedArtifact, Some(d), &args.out);
    }
    // R3: petición y parámetros.
    let names = request::slot_names(&bundle.program);
    let text = match (&args.request, args.params.is_empty()) {
        (Some(path), _) => match fs::read_to_string(path) {
            Ok(t) => Ok(t),
            Err(e) => {
                return run.finish(
                    Status::InvalidInput,
                    Some(format!("--request: {e}")),
                    &args.out,
                );
            }
        },
        (None, _) => request::render(&bundle.request, &names, &args.params),
    };
    let typed = text.and_then(|t| {
        run.record.request_sha256 = Some(sha256::hex(t.as_bytes()));
        let texts = request::match_request(&bundle.request, &names, &t)?;
        request::typed_values(&bundle.program, &texts)
    });
    let values = match typed {
        Ok(v) => v,
        Err(rej) => {
            let d = rej.to_string();
            run.record.rejection = Some(rej);
            return run.finish(Status::Rejected, Some(d), &args.out);
        }
    };
    run.record.parameters = values
        .iter()
        .map(|(k, v)| (k.clone(), param_json(v)))
        .collect();
    // Entradas del contrato.
    for spec in &bundle.program.contract.inputs {
        let Some((_, path)) = args.inputs.iter().find(|(k, _)| *k == spec.path) else {
            return run.finish(
                Status::InvalidInput,
                Some(format!("falta --input {}=<ruta>", spec.path)),
                &args.out,
            );
        };
        let Ok(bytes) = fs::read(path) else {
            return run.finish(
                Status::InvalidInput,
                Some(format!("no se puede leer {}", path.display())),
                &args.out,
            );
        };
        if spec.format == FileFormat::Json && serde_json::from_slice::<Value>(&bytes).is_err() {
            return run.finish(
                Status::InvalidInput,
                Some(format!("{} no es JSON", spec.path)),
                &args.out,
            );
        }
        run.record
            .inputs
            .insert(spec.path.clone(), sha256::hex(&bytes));
    }
    if let Some((k, _)) = args
        .inputs
        .iter()
        .find(|(k, _)| !bundle.program.contract.inputs.iter().any(|s| s.path == *k))
    {
        let d = Rejection::UnknownParameter {
            parameter: format!("--input {k}"),
        }
        .to_string();
        return run.finish(Status::InvalidInput, Some(d), &args.out);
    }
    // R4: entorno.
    let (env_ok, env) = probe_environment(&bundle);
    run.record.environment = env;
    if !env_ok {
        return run.finish(
            Status::RefusedEnvironment,
            Some("el entorno no es el fijado".to_owned()),
            &args.out,
        );
    }
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |d| d.as_nanos());
    let work = args.work.clone().unwrap_or_else(|| {
        std::env::temp_dir().join(format!("skillc-run-{}-{nanos}", std::process::id()))
    });
    let _ = fs::remove_dir_all(&work);
    if let Err(e) = fs::create_dir_all(&work) {
        return run.finish(
            Status::InvalidInput,
            Some(format!("directorio de trabajo: {e}")),
            &args.out,
        );
    }
    for a in &bundle.program.artifacts {
        if let Err(e) = fs::copy(bundle.compiled_path(&a.id.0), work.join(&a.id.0)) {
            return run.finish(
                Status::RefusedArtifact,
                Some(format!("{}: {e}", a.id.0)),
                &args.out,
            );
        }
    }
    for (k, path) in &args.inputs {
        if let Err(e) = fs::copy(path, work.join(k)) {
            return run.finish(Status::InvalidInput, Some(format!("{k}: {e}")), &args.out);
        }
    }
    // R5: pasos en orden de dependencias.
    let order = match bundle.program.execution_order() {
        Ok(o) => o,
        Err(e) => return run.finish(Status::RefusedArtifact, Some(e.to_string()), &args.out),
    };
    let params_json = serde_json::to_string(&run.record.parameters).unwrap_or_default();
    let initial = snapshot(&work);
    let mut final_status = None;
    for (i, step) in order.iter().enumerate() {
        let before = snapshot(&work);
        let name = format!("skillc-run-{}-{nanos}-{i}", std::process::id());
        let mount = format!("{}:{}", work.display(), bundle.program.environment.workdir);
        let mut cmd = Command::new("docker");
        cmd.env("SKILLC_PARAMS", &params_json).args([
            "run",
            "--rm",
            "--name",
            &name,
            "--network",
            "none",
            "--read-only",
            "--tmpfs",
            "/tmp",
            "--cpus",
            "1",
            "--memory",
            "4g",
            "--pids-limit",
            "256",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "-e",
            "PYTHONDONTWRITEBYTECODE=1",
            "-e",
            "SKILLC_PARAMS",
            "-v",
            &mount,
            "-w",
            &bundle.program.environment.workdir,
            &bundle.program.environment.base_image,
            "sh",
            "-c",
            STEP_WRAPPER,
            "sh",
            &step.run.0,
        ]);
        let (code, timed_out, stdout, stderr, secs) =
            run_with_timeout(&mut cmd, &name, Duration::from_secs(args.timeout_s));
        let (cpu, mem, stderr) = parse_resources(&stderr);
        let after = snapshot(&work);
        run.record.steps.push(StepRun {
            step: step.id.0.clone(),
            file: step.run.0.clone(),
            exit_code: code,
            timed_out,
            wall_seconds: secs,
            cpu_seconds: cpu,
            memory_peak_bytes: mem,
            written: after
                .iter()
                .filter(|(k, v)| before.get(*k) != Some(*v))
                .map(|(k, _)| k.clone())
                .collect(),
            stdout_tail: tail(&stdout, 5),
            stderr_tail: tail(&stderr, 8),
        });
        final_status = if timed_out {
            Some(Status::Timeout)
        } else if code == Some(bundle.program.contract.rejection_exit_code) {
            Some(Status::RejectedByProgram)
        } else if code == Some(0) {
            None
        } else {
            Some(Status::Failed)
        };
        if final_status.is_some() {
            break;
        }
    }
    // R6: efectos.
    let fx = effects::evaluate(&initial, &snapshot(&work), &bundle.program.contract, |p| {
        fs::read(work.join(p)).is_ok_and(|b| serde_json::from_slice::<Value>(&b).is_ok())
    });
    let mut checks = vec![
        (
            "artifact_integrity",
            "El código ejecutado es el congelado y se deriva exactamente del original",
            true,
        ),
        (
            "request_in_scope",
            "La petición sigue la plantilla compilada y sus valores son del tipo de cada parámetro",
            true,
        ),
        (
            "environment_pinned",
            "Imagen, intérprete y paquetes fijados; sin red y con permisos mínimos",
            true,
        ),
    ];
    checks.push((
        "exit_codes",
        "Todos los pasos terminaron con código 0",
        final_status.is_none(),
    ));
    checks.push((
        "writes_authorized",
        "Solo se escribieron salidas permitidas; nada borrado ni modificado",
        fx.deleted.is_empty() && fx.unauthorized.is_empty() && fx.modified_inputs.is_empty(),
    ));
    checks.push((
        "outputs_present",
        "Existen todas las salidas del contrato y las JSON se pueden leer",
        fx.missing_outputs.is_empty() && fx.invalid_outputs.is_empty(),
    ));
    let this_run: Vec<ConditionReport> = checks
        .into_iter()
        .map(|(id, s, pass)| ConditionReport {
            id: id.to_owned(),
            statement: s.to_owned(),
            verification: Verification::ThisRun,
            pass: Some(pass),
        })
        .collect();
    run.record.conditions.splice(0..0, this_run);
    let effects_ok = fx.ok();
    run.record.effects = Some(fx);
    let status = final_status.unwrap_or(if effects_ok {
        Status::Completed
    } else {
        Status::EffectsViolation
    });
    // Entrega: solo si se completó.
    if status == Status::Completed {
        let _ = fs::create_dir_all(&args.out);
        for o in &bundle.program.contract.outputs {
            if fs::copy(work.join(&o.path), args.out.join(&o.path)).is_ok() {
                run.record.outputs_delivered.push(o.path.clone());
            }
        }
    }
    if !args.keep_work {
        let _ = fs::remove_dir_all(&work);
    }
    let detail = match status {
        Status::Completed => None,
        _ => run.record.steps.last().map(|s| s.stderr_tail.join(" | ")),
    };
    run.finish(status, detail, &args.out)
}
