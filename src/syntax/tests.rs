//! Pruebas del diseño de la IR con comandos **reales** del corpus (fixtures de E1.04.02.02), construidos a mano.
//! Todavía no hay conversión desde los parsers (E1.04.02.03.02+): aquí se comprueba que los tipos pueden
//! representar lo observado y que sus invariantes se detectan.

use super::*;

/// Rango de la primera aparición de `needle` en `text` (evita escribir posiciones de bytes a mano).
fn span_of(text: &str, needle: &str) -> SourceSpan {
    let start = text.find(needle).expect("el fragmento está en el texto");
    span_at(start, needle.len())
}

fn span_at(start: usize, len: usize) -> SourceSpan {
    let start = u32::try_from(start).unwrap();
    SourceSpan::new(start, start + u32::try_from(len).unwrap())
}

fn whole(text: &str) -> SourceSpan {
    span_at(0, text.len())
}

fn command(text: &str, words: &[&str]) -> Node {
    let words: Vec<Word> = words
        .iter()
        .map(|w| Word::literal(span_of(text, w), w))
        .collect();
    let span = SourceSpan::new(words[0].span.start, words.last().unwrap().span.end);
    Node {
        span,
        kind: NodeKind::Command(Command {
            assignments: vec![],
            words,
            redirections: vec![],
            payloads: vec![],
        }),
    }
}

fn bash() -> Dialect {
    Dialect {
        language: Language::Bash,
        version: None,
        basis: DialectBasis::Unknown,
    }
}

fn location(unit: &str) -> TraceLocation {
    TraceLocation {
        source: "skillsbench_v2".into(),
        unit: unit.into(),
        event: 0,
    }
}

/// Fixture B02 (`OpenHands`, reconstruido desde el eco del terminal): el heredoc pertenece a `python3`, no a la
/// lista `cd && python3` donde lo cuelga tree-sitter.
fn b02() -> Invocation {
    let text = "cd /root && python3 << 'EOF'\nimport zipfile\nwith zipfile.ZipFile('data.xlsx') as z:\n    for n in z.namelist():\n        print(n)\nEOF";
    let body_start = text.find("import").unwrap();
    let body_end = text.rfind("EOF").unwrap();
    let body = span_at(body_start, body_end - body_start);
    let heredoc_span = SourceSpan::new(
        span_of(text, "<<").start,
        u32::try_from(text.len()).unwrap(),
    );

    let cd = command(text, &["cd", "/root"]);
    let mut python = command(text, &["python3"]);
    let NodeKind::Command(cmd) = &mut python.kind else {
        unreachable!()
    };
    python.span.end = heredoc_span.end;
    cmd.redirections.push(Redirection {
        span: heredoc_span,
        fd: None,
        kind: RedirectionKind::Heredoc(Heredoc {
            delimiter: "EOF".into(),
            quoted: true,
            body,
        }),
    });
    cmd.payloads.push(Payload {
        site: heredoc_span,
        language: Language::Python,
        kind: PayloadKind::StdinHeredoc,
        content: PayloadContent::Available {
            layer: LayerId(1),
            dynamic: false,
        },
    });

    let root = Node {
        span: whole(text),
        kind: NodeKind::AndOr {
            op: AndOrOp::And,
            left: Box::new(cd),
            right: Box::new(python),
        },
    };
    let shell = Layer {
        id: LayerId(0),
        dialect: bash(),
        text: text.into(),
        provenance: Provenance::Reconstructed {
            method: ReconstructionMethod::TerminalEchoVerifiedAgainstTitle,
        },
        syntax: LayerSyntax::Shell { root },
        diagnostics: vec![Diagnostic {
            span: Some(heredoc_span),
            kind: DiagnosticKind::Normalization {
                normalization: Normalization::RedirectReattachedToLastCommand,
            },
            producer: "skillc normalizer".into(),
        }],
    };
    let python_layer = Layer {
        id: LayerId(1),
        dialect: Dialect {
            language: Language::Python,
            version: Some("3.12".into()),
            basis: DialectBasis::Declared,
        },
        text: body.slice(text).unwrap().into(),
        provenance: Provenance::Derived {
            parent: LayerId(0),
            decoding: Decoding::Verbatim,
        },
        syntax: LayerSyntax::Python(PythonSummary {
            statements: 2,
            imports: vec!["zipfile".into()],
        }),
        diagnostics: vec![],
    };
    Invocation {
        id: "B02".into(),
        harness: "openhands".into(),
        location: location("financial-modeling-qa__pr2-missing-capped5-50fb9f0716"),
        input: InvocationInput::Script {
            layers: vec![shell, python_layer],
        },
    }
}

#[test]
fn b02_is_valid_and_keeps_normalization_and_provenance_apart() {
    let inv = b02();
    assert_eq!(inv.validate(), vec![]);
    let [shell, python] = inv.layers() else {
        panic!("dos capas")
    };
    // La normalización deja la capa «correcta tras normalizar»...
    assert_eq!(shell.syntax_status(), SyntaxStatus::Normalized);
    assert_eq!(python.syntax_status(), SyntaxStatus::Clean);
    // ...pero no convierte el texto reconstruido en registrado, ni en la capa ni en el Python que deriva de ella.
    assert_eq!(
        inv.provenance_level(LayerId(0)),
        Some(ProvenanceLevel::Reconstructed)
    );
    assert_eq!(
        inv.provenance_level(LayerId(1)),
        Some(ProvenanceLevel::Reconstructed)
    );
    assert!(python.text.starts_with("import zipfile\n"));
}

#[test]
fn commands_are_found_in_order() {
    let inv = b02();
    let LayerSyntax::Shell { root } = &inv.layers()[0].syntax else {
        panic!("capa de shell")
    };
    let argv: Vec<_> = root
        .commands()
        .iter()
        .map(|c| c.static_argv().unwrap())
        .collect();
    assert_eq!(argv, vec![vec!["cd", "/root"], vec!["python3"]]);
}

#[test]
fn json_round_trip_is_lossless() {
    let inv = b02();
    let json = serde_json::to_string(&inv).unwrap();
    assert!(json.contains(r#""type":"and_or""#));
    assert!(json.contains(r#""level":"reconstructed""#));
    let back: Invocation = serde_json::from_str(&json).unwrap();
    assert_eq!(back, inv);
}

/// B17: la estructura **correcta** (la que E1.04.02.03.02 debe producir) es expresable:
/// `cd /root && (python optimize.py 2>&1 | grep … | tail -40)`.
#[test]
fn b17_correct_precedence_is_representable() {
    let text = r#"cd /root && python optimize.py 2>&1 | grep -v "x" | tail -40"#;
    let mut python = command(text, &["python", "optimize.py"]);
    let redirect = span_of(text, "2>&1");
    python.span.end = redirect.end;
    if let NodeKind::Command(cmd) = &mut python.kind {
        cmd.redirections.push(Redirection {
            span: redirect,
            fd: Some(2),
            kind: RedirectionKind::Duplicate {
                target: Word::literal(span_of(text, "1 |"), "1"),
            },
        });
    }
    let pipeline = Node {
        span: SourceSpan::new(python.span.start, u32::try_from(text.len()).unwrap()),
        kind: NodeKind::Pipeline {
            stages: vec![
                python,
                command(text, &["grep", "-v"]),
                command(text, &["tail", "-40"]),
            ],
        },
    };
    let root = Node {
        span: whole(text),
        kind: NodeKind::AndOr {
            op: AndOrOp::And,
            left: Box::new(command(text, &["cd", "/root"])),
            right: Box::new(pipeline),
        },
    };
    let NodeKind::AndOr { right, .. } = &root.kind else {
        unreachable!()
    };
    assert!(matches!(&right.kind, NodeKind::Pipeline { stages } if stages.len() == 3));
    assert_eq!(root.commands().len(), 4);
}

/// P03 (Codex en Windows): tres capas. La capa externa es un argv POSIX cuyo elemento `-Command` es un script
/// de PowerShell. `rg "cargo test"` es **un** comando (`rg`) con un argumento: `cargo` no es un comando.
#[test]
fn codex_windows_layers_compose() {
    let script = r#"rg -n "cargo test" AGENTS.md"#;
    let outer = format!("powershell.exe -NoProfile -Command '{script}'");
    let outer_root = command(&outer, &["powershell.exe", "-NoProfile", "-Command"]);
    let mut outer_root = outer_root;
    let site = span_of(&outer, &format!("'{script}'"));
    outer_root.span.end = site.end;
    if let NodeKind::Command(cmd) = &mut outer_root.kind {
        cmd.words.push(Word::literal(site, script));
        cmd.payloads.push(Payload {
            site,
            language: Language::PowerShell,
            kind: PayloadKind::InlineArgument {
                flag: "-Command".into(),
            },
            content: PayloadContent::Available {
                layer: LayerId(1),
                dynamic: false,
            },
        });
    }
    let mut rg = command(script, &["rg", "-n"]);
    let quoted = span_of(script, r#""cargo test""#);
    let file = span_of(script, "AGENTS.md");
    rg.span.end = file.end;
    if let NodeKind::Command(cmd) = &mut rg.kind {
        cmd.words.push(Word {
            span: quoted,
            parts: vec![WordPart::Literal {
                text: "cargo test".into(),
                quoting: Quoting::Double,
            }],
        });
        cmd.words.push(Word::literal(file, "AGENTS.md"));
    }
    let inv = Invocation {
        id: "P03".into(),
        harness: "codex".into(),
        location: location("11_codex_A_control_T3_tests_r1"),
        input: InvocationInput::Script {
            layers: vec![
                Layer {
                    id: LayerId(0),
                    dialect: Dialect {
                        language: Language::PosixArgv,
                        version: None,
                        basis: DialectBasis::Unknown,
                    },
                    text: outer.clone(),
                    provenance: Provenance::Recorded {
                        field: "item.command".into(),
                    },
                    syntax: LayerSyntax::Shell { root: outer_root },
                    diagnostics: vec![],
                },
                Layer {
                    id: LayerId(1),
                    dialect: Dialect {
                        language: Language::PowerShell,
                        version: Some("5.1".into()),
                        basis: DialectBasis::Observed,
                    },
                    text: script.into(),
                    provenance: Provenance::Derived {
                        parent: LayerId(0),
                        decoding: Decoding::PosixArgvElement,
                    },
                    syntax: LayerSyntax::Shell { root: rg },
                    diagnostics: vec![],
                },
            ],
        },
    };
    assert_eq!(inv.validate(), vec![]);
    let LayerSyntax::Shell { root } = &inv.layers()[1].syntax else {
        panic!()
    };
    let names: Vec<_> = root
        .commands()
        .iter()
        .filter_map(|c| c.name()?.static_value())
        .collect();
    assert_eq!(names, vec!["rg"]);
    assert_eq!(
        inv.provenance_level(LayerId(1)),
        Some(ProvenanceLevel::Recorded)
    );
}

#[test]
fn absent_script_has_no_layer() {
    // `python3 solve.py` sin un `cat > solve.py` previo: la referencia existe; el programa, no.
    let payload = Payload {
        site: SourceSpan::new(8, 16),
        language: Language::Python,
        kind: PayloadKind::ScriptFile {
            path: Word::literal(SourceSpan::new(8, 16), "solve.py"),
        },
        content: PayloadContent::Absent {
            reason: AbsenceReason::NotInTrace,
        },
    };
    assert!(!matches!(payload.content, PayloadContent::Available { .. }));
}

#[test]
fn terminal_input_and_unavailable_are_not_programs() {
    let ctrl_c = Invocation {
        id: "c2533".into(),
        harness: "openhands".into(),
        location: location("trial"),
        input: InvocationInput::Terminal(TerminalInput {
            text: "C-c".into(),
            provenance: Provenance::Recorded {
                field: "acp.title".into(),
            },
            keys: vec![TerminalKey::Control { key: 'c' }],
        }),
    };
    assert_eq!(ctrl_c.layers(), []);
    assert_eq!(ctrl_c.validate(), vec![]);
    let claude = Invocation {
        id: "x".into(),
        harness: "claude-code".into(),
        location: location("trial"),
        input: InvocationInput::Unavailable {
            reason: UnavailableReason::NotRecorded,
        },
    };
    assert_eq!(claude.layers(), []);
}

#[test]
fn word_static_value_requires_only_literals() {
    let span = SourceSpan::new(0, 5);
    assert_eq!(
        Word::literal(span, "a.py").static_value().as_deref(),
        Some("a.py")
    );
    let dynamic = Word {
        span,
        parts: vec![
            WordPart::Parameter {
                name: "dir".into(),
                quoting: Quoting::Double,
            },
            WordPart::Literal {
                text: "/out.json".into(),
                quoting: Quoting::Unquoted,
            },
        ],
    };
    assert_eq!(dynamic.static_value(), None);
}

#[test]
fn unsupported_keeps_nested_commands() {
    // Un nodo no soportado no puede esconder comandos: el análisis conservador los sigue viendo.
    let text = "coproc { rm -rf build; }";
    let node = Node {
        span: whole(text),
        kind: NodeKind::Unsupported {
            construct: "coproc".into(),
            nested: vec![command(text, &["rm", "-rf", "build"])],
        },
    };
    assert_eq!(node.commands().len(), 1);
}

#[test]
fn validate_reports_broken_invariants() {
    let mut inv = b02();
    let InvocationInput::Script { layers } = &mut inv.input else {
        unreachable!()
    };
    layers[1].provenance = Provenance::Derived {
        parent: LayerId(1),
        decoding: Decoding::Verbatim,
    };
    layers[0].diagnostics.push(Diagnostic {
        span: Some(SourceSpan::new(0, 10_000)),
        kind: DiagnosticKind::UncoveredText,
        producer: "test".into(),
    });
    let violations = inv.validate();
    assert!(violations.contains(&Violation::BadParent {
        layer: LayerId(1),
        parent: LayerId(1)
    }));
    assert!(violations.contains(&Violation::BadSpan {
        layer: LayerId(0),
        span: SourceSpan::new(0, 10_000)
    }));
    // Una cadena de derivación inválida no tiene nivel de procedencia: no se inventa uno.
    assert_eq!(inv.provenance_level(LayerId(1)), None);
}

#[test]
fn box_makes_recursive_types_sized() {
    use std::mem::size_of;
    // Un `Box` es un puntero: su tamaño no depende de lo que apunta. Por eso `AndOr` puede contener dos nodos.
    assert_eq!(size_of::<Box<Node>>(), size_of::<usize>());
    // El nodo entero tiene un tamaño fijo y moderado: la variante más grande (`Command`, cuatro `Vec`) lo marca.
    eprintln!(
        "size_of: Node = {}, NodeKind = {}, Command = {}, Box<Node> = {}, Vec<Node> = {}",
        size_of::<Node>(),
        size_of::<NodeKind>(),
        size_of::<Command>(),
        size_of::<Box<Node>>(),
        size_of::<Vec<Node>>()
    );
    assert!(size_of::<Node>() <= 128, "{}", size_of::<Node>());
}
