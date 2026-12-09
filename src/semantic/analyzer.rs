//! Analizador estructural (Nivel 1, `pulldown-cmark`) y semántico local conservador (Nivel 2).

use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::Path;

use pulldown_cmark::{CodeBlockKind, Event, MetadataBlockKind, Options, Parser, Tag, TagEnd};

use crate::compiler::sha256;
use crate::registry::Effect;

use super::{
    Ambiguity, AnalysisSummary, Constraint, ConstraintKind, ConstraintScope, ControlFlowHint,
    ControlFlowKind, InstructionKind, Objective, OperationNature, ResourceKind, ResourceReference,
    SEMANTIC_SCHEMA_VERSION, SemanticError, SemanticInstruction, SemanticProvenance,
    SemanticSkillModel, SkillSource, SourceSpan,
};

const KNOWN_CLI_COMMANDS: &[&str] = &[
    "pdftotext",
    "qpdf",
    "pdftk",
    "pdfimages",
    "find",
    "mkdir",
    "mv",
    "cp",
    "rm",
    "sed",
    "awk",
    "grep",
    "du",
    "ls",
    "cat",
    "head",
    "tail",
    "python",
    "python3",
    "pip",
    "bash",
    "sh",
];

const KNOWN_PYTHON_LIBS: &[&str] = &[
    "difflib",
    "rapidfuzz",
    "pypdf",
    "pdfplumber",
    "reportlab",
    "pytesseract",
    "pdf2image",
    "pandas",
    "numpy",
    "scipy",
    "openpyxl",
    "python-docx",
    "docx",
    "pptx",
    "re",
];

/// Analiza un archivo `SKILL.md` (o un directorio que lo contenga) aplicando Nivel 1 + Nivel 2.
///
/// # Errors
/// Devuelve `SemanticError::Io` si no puede leerse el archivo o `SemanticError::EmptyDocument`
/// si el contenido está vacío.
pub fn analyze_skill_path(path: &Path) -> Result<SemanticSkillModel, SemanticError> {
    let md_path = if path.is_dir() {
        path.join("SKILL.md")
    } else {
        path.to_path_buf()
    };
    let bytes =
        fs::read(&md_path).map_err(|e| SemanticError::Io(format!("{}: {e}", md_path.display())))?;
    let content = String::from_utf8(bytes)
        .map_err(|e| SemanticError::Io(format!("UTF-8 inválido en {}: {e}", md_path.display())))?;
    if content.trim().is_empty() {
        return Err(SemanticError::EmptyDocument(md_path.display().to_string()));
    }

    let skill_dir = md_path.parent().unwrap_or_else(|| Path::new("."));
    let sibling_files = collect_sibling_files(skill_dir);
    let fallback_id = skill_dir
        .file_name()
        .and_then(|n| n.to_str())
        .unwrap_or("unknown-skill")
        .to_string();

    Ok(analyze_skill_str(
        &content,
        &md_path,
        &fallback_id,
        &sibling_files,
    ))
}

/// Analiza el contenido textual de un `SKILL.md` sin depender de E/S externa.
#[must_use]
pub fn analyze_skill_str(
    content: &str,
    path: &Path,
    fallback_skill_id: &str,
    sibling_files: &[String],
) -> SemanticSkillModel {
    let line_starts = compute_line_starts(content);
    let sibling_set: BTreeSet<String> = sibling_files.iter().cloned().collect();

    let mut state = ParseState::new(content, &line_starts, &sibling_set);
    let opts = Options::ENABLE_TABLES
        | Options::ENABLE_YAML_STYLE_METADATA_BLOCKS
        | Options::ENABLE_STRIKETHROUGH;
    let parser = Parser::new_ext(content, opts);

    for (event, range) in parser.into_offset_iter() {
        state.handle_event(event, range.start, range.end);
    }

    state.finalize(path, fallback_skill_id, sibling_files)
}

struct ParseState<'a> {
    content: &'a str,
    line_starts: &'a [usize],
    sibling_set: &'a BTreeSet<String>,

    frontmatter_raw: Option<(String, usize, usize)>,
    frontmatter: BTreeMap<String, String>,
    declared_allowed_tools: Vec<String>,
    title: Option<String>,

    section_stack: Vec<(u8, String)>,
    total_sections: usize,

    in_heading: Option<(u8, usize, String)>,
    in_metadata: Option<(usize, String)>,
    in_code_block: Option<(Option<String>, usize, String)>,
    text_block_stack: Vec<(BlockContext, usize, String)>,
    in_link: Option<(String, usize, String)>,

    objectives: Vec<Objective>,
    instructions: Vec<SemanticInstruction>,
    constraints: Vec<Constraint>,
    control_flow: Vec<ControlFlowHint>,
    resources: Vec<ResourceReference>,
    seen_resources: BTreeSet<(String, String)>,
    ambiguities: Vec<Ambiguity>,
    seen_ambiguities: BTreeSet<String>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum BlockContext {
    Paragraph,
    ListItem,
    TableRow,
}

impl<'a> ParseState<'a> {
    fn new(content: &'a str, line_starts: &'a [usize], sibling_set: &'a BTreeSet<String>) -> Self {
        Self {
            content,
            line_starts,
            sibling_set,
            frontmatter_raw: None,
            frontmatter: BTreeMap::new(),
            declared_allowed_tools: Vec::new(),
            title: None,
            section_stack: Vec::new(),
            total_sections: 0,
            in_heading: None,
            in_metadata: None,
            in_code_block: None,
            text_block_stack: Vec::new(),
            in_link: None,
            objectives: Vec::new(),
            instructions: Vec::new(),
            constraints: Vec::new(),
            control_flow: Vec::new(),
            resources: Vec::new(),
            seen_resources: BTreeSet::new(),
            ambiguities: Vec::new(),
            seen_ambiguities: BTreeSet::new(),
        }
    }

    fn section_path(&self) -> Vec<String> {
        self.section_stack
            .iter()
            .map(|(_, title)| title.clone())
            .collect()
    }

    fn make_span(&self, start_byte: usize, end_byte: usize) -> SourceSpan {
        let clamped_start = start_byte.min(self.content.len());
        let clamped_end = end_byte.clamp(clamped_start, self.content.len());
        let start_line = byte_to_line(self.line_starts, clamped_start);
        let end_line = byte_to_line(
            self.line_starts,
            clamped_end.saturating_sub(1).max(clamped_start),
        );
        let raw = self.content.get(clamped_start..clamped_end).unwrap_or("");
        SourceSpan {
            start_line,
            end_line,
            start_byte: clamped_start,
            end_byte: clamped_end,
            excerpt: truncate_excerpt(raw, 180),
        }
    }

    #[allow(clippy::too_many_lines)]
    fn handle_event(&mut self, event: Event<'_>, start: usize, end: usize) {
        match event {
            Event::Start(Tag::MetadataBlock(MetadataBlockKind::YamlStyle)) => {
                self.in_metadata = Some((start, String::new()));
            }
            Event::End(TagEnd::MetadataBlock(MetadataBlockKind::YamlStyle)) => {
                if let Some((m_start, buf)) = self.in_metadata.take() {
                    self.frontmatter_raw = Some((buf, m_start, end));
                }
            }
            Event::Start(Tag::Heading { level, .. }) => {
                self.in_heading = Some((level as u8, start, String::new()));
            }
            Event::End(TagEnd::Heading(_)) => {
                if let Some((lvl, h_start, text)) = self.in_heading.take() {
                    let clean = collapse_ws(&text);
                    if !clean.is_empty() {
                        if lvl == 1 && self.title.is_none() {
                            self.title = Some(clean.clone());
                        }
                        while self.section_stack.last().is_some_and(|(l, _)| *l >= lvl) {
                            self.section_stack.pop();
                        }
                        self.section_stack.push((lvl, clean.clone()));
                        self.total_sections += 1;
                        self.inspect_heading_semantics(&clean, h_start, end);
                    }
                }
            }
            Event::Start(Tag::CodeBlock(kind)) => {
                let lang = match kind {
                    CodeBlockKind::Fenced(info) => {
                        let token = info.split_whitespace().next().unwrap_or("").trim();
                        if token.is_empty() {
                            None
                        } else {
                            Some(token.to_ascii_lowercase())
                        }
                    }
                    CodeBlockKind::Indented => None,
                };
                self.in_code_block = Some((lang, start, String::new()));
            }
            Event::End(TagEnd::CodeBlock) => {
                if let Some((lang, c_start, code)) = self.in_code_block.take() {
                    self.process_code_block(lang, &code, c_start, end);
                }
            }
            Event::Start(Tag::Link { dest_url, .. }) => {
                self.in_link = Some((dest_url.to_string(), start, String::new()));
            }
            Event::End(TagEnd::Link) => {
                if let Some((dest, l_start, _label)) = self.in_link.take() {
                    self.record_link_resource(&dest, l_start, end);
                }
            }
            Event::Start(Tag::Paragraph) => {
                self.text_block_stack
                    .push((BlockContext::Paragraph, start, String::new()));
            }
            Event::End(TagEnd::Paragraph) => {
                if matches!(
                    self.text_block_stack.last(),
                    Some((BlockContext::Paragraph, _, _))
                ) {
                    if let Some((_, b_start, text)) = self.text_block_stack.pop() {
                        let inside_item = self
                            .text_block_stack
                            .iter()
                            .any(|(c, _, _)| *c == BlockContext::ListItem);
                        self.process_text_block(&text, b_start, end, inside_item);
                    }
                }
            }
            Event::Start(Tag::Item) => {
                self.text_block_stack
                    .push((BlockContext::ListItem, start, String::new()));
            }
            Event::End(TagEnd::Item) => {
                if matches!(
                    self.text_block_stack.last(),
                    Some((BlockContext::ListItem, _, _))
                ) {
                    if let Some((_, b_start, text)) = self.text_block_stack.pop() {
                        self.process_text_block(&text, b_start, end, true);
                    }
                }
            }
            Event::Start(Tag::TableRow) => {
                self.text_block_stack
                    .push((BlockContext::TableRow, start, String::new()));
            }
            Event::End(TagEnd::TableRow) => {
                if matches!(
                    self.text_block_stack.last(),
                    Some((BlockContext::TableRow, _, _))
                ) {
                    if let Some((_, b_start, text)) = self.text_block_stack.pop() {
                        self.process_text_block(&text, b_start, end, false);
                    }
                }
            }
            Event::Text(t) => self.push_text(&t),
            Event::Code(c) => {
                self.push_text(&format!("`{c}`"));
                self.inspect_inline_code(&c, start, end);
            }
            Event::SoftBreak | Event::HardBreak => self.push_text(" "),
            _ => {}
        }
    }

    fn push_text(&mut self, s: &str) {
        if let Some((_, buf)) = &mut self.in_metadata {
            buf.push_str(s);
            return;
        }
        if let Some((_, _, buf)) = &mut self.in_code_block {
            buf.push_str(s);
            return;
        }
        if let Some((_, _, buf)) = &mut self.in_heading {
            buf.push_str(s);
        }
        if let Some((_, _, buf)) = &mut self.in_link {
            buf.push_str(s);
        }
        if let Some((ctx, _, buf)) = self.text_block_stack.last_mut() {
            if *ctx == BlockContext::TableRow && !buf.is_empty() && !buf.ends_with(" | ") {
                buf.push_str(" | ");
            }
            buf.push_str(s);
        }
    }

    fn inspect_heading_semantics(&mut self, heading: &str, start: usize, end: usize) {
        let low = heading.to_ascii_lowercase();
        let span = self.make_span(start, end);
        if low.contains("do not") || low.contains("never") || low.contains("anti-pattern") {
            self.push_constraint(
                ConstraintKind::Prohibition,
                ConstraintScope::Global,
                heading,
                SemanticProvenance::Explicit,
                span.clone(),
            );
        }
        if low.contains("error protocol") || low.contains("3-strike") {
            self.push_control_flow(
                ControlFlowKind::ExceptionHandling,
                heading,
                SemanticProvenance::Explicit,
                span,
            );
        }
    }

    fn process_text_block(&mut self, raw: &str, start: usize, end: usize, is_list_item: bool) {
        let text = collapse_ws(raw);
        if text.len() < 4 {
            return;
        }
        let sec = self.section_path();
        let kind = classify_section_kind(&sec);
        let span = self.make_span(start, end);

        // Primer párrafo de Overview o bajo H1 como objetivo explícito secundario
        if self.objectives.len() < 2
            && !is_list_item
            && (sec.len() <= 1
                || sec
                    .last()
                    .is_some_and(|s| s.to_ascii_lowercase().contains("overview")))
        {
            self.objectives.push(Objective {
                id: format!("obj_{}", self.objectives.len() + 1),
                text: text.clone(),
                provenance: SemanticProvenance::Explicit,
                span: span.clone(),
            });
        }

        // Extraer recursos mencionados en prosa (archivos hermanos o rutas)
        self.scan_text_for_resources(&text, start, end);

        // Si el bloque pertenece a ejemplos, registrar como Example sin contaminar restricciones operativas
        if kind == InstructionKind::Example {
            self.push_instruction(
                kind,
                OperationNature::Unknown,
                text,
                None,
                SemanticProvenance::Explicit,
                span,
            );
            return;
        }

        // Nivel 2: detectar restricciones normativas (prohibiciones, obligatorias, preferencias)
        let constraint_hit = detect_constraint(&text, &sec);
        if let Some((ckind, cscope)) = constraint_hit {
            self.push_constraint(
                ckind,
                cscope,
                &text,
                SemanticProvenance::Inferred,
                span.clone(),
            );
        }

        // Nivel 2: detectar flujo de control (condiciones, iteraciones, excepciones)
        if let Some(cf_kind) = detect_control_flow(&text) {
            self.push_control_flow(cf_kind, &text, SemanticProvenance::Inferred, span.clone());
        }

        // Registrar instrucción operativa o documentación
        let effective_kind = if kind == InstructionKind::Operational
            || (is_list_item && looks_like_operational_step(&text))
        {
            InstructionKind::Operational
        } else {
            kind
        };

        let nature = if effective_kind == InstructionKind::Operational {
            classify_operation_nature(&text)
        } else {
            OperationNature::Unknown
        };

        if effective_kind == InstructionKind::Operational {
            self.detect_text_ambiguities(&text, nature, &span);
        }

        self.push_instruction(
            effective_kind,
            nature,
            text,
            None,
            if effective_kind == InstructionKind::Operational {
                SemanticProvenance::Inferred
            } else {
                SemanticProvenance::Explicit
            },
            span,
        );
    }

    fn process_code_block(&mut self, lang: Option<String>, code: &str, start: usize, end: usize) {
        let trimmed = code.trim();
        if trimmed.is_empty() {
            return;
        }
        let sec = self.section_path();
        let kind = classify_section_kind(&sec);
        let span = self.make_span(start, end);

        self.scan_code_for_resources(lang.as_deref(), trimmed, start, end);

        if kind != InstructionKind::Example {
            // Detectar restricciones dentro de prompts embebidos o comentarios explícitos
            for line in trimmed.lines() {
                let l = line.trim();
                let low = l.to_ascii_lowercase();
                if low.contains("must ")
                    || low.contains("avoid ")
                    || low.contains("never ")
                    || low.contains("do not ")
                {
                    if let Some((ckind, cscope)) = detect_constraint(l, &sec) {
                        self.push_constraint(
                            ckind,
                            cscope,
                            l,
                            SemanticProvenance::Inferred,
                            span.clone(),
                        );
                    }
                }
            }
        }

        let nature = if kind == InstructionKind::Example {
            OperationNature::Unknown
        } else {
            match lang.as_deref() {
                Some("python" | "py" | "bash" | "sh" | "shell") => OperationNature::Execute,
                Some("json" | "markdown" | "md") => OperationNature::Generate,
                _ => OperationNature::Unknown,
            }
        };

        self.push_instruction(
            kind,
            nature,
            trimmed.to_string(),
            lang,
            SemanticProvenance::Explicit,
            span,
        );
    }

    fn inspect_inline_code(&mut self, code: &str, start: usize, end: usize) {
        let token = code.trim();
        if token.is_empty() || token.len() > 120 {
            return;
        }
        let norm = token.trim_start_matches("./");
        if self.sibling_set.contains(norm) {
            let kind = classify_path_resource_kind(norm);
            self.record_resource(kind, norm, true, SemanticProvenance::Explicit, start, end);
            return;
        }
        if looks_like_file_path(token) {
            let kind = classify_path_resource_kind(token);
            let exists = self.sibling_set.contains(norm);
            self.record_resource(
                kind,
                token,
                exists,
                SemanticProvenance::Explicit,
                start,
                end,
            );
        } else if KNOWN_PYTHON_LIBS.contains(&token) {
            self.record_resource(
                ResourceKind::Tool,
                token,
                false,
                SemanticProvenance::Explicit,
                start,
                end,
            );
        }
    }

    fn record_link_resource(&mut self, dest: &str, start: usize, end: usize) {
        let clean = dest.trim();
        if clean.is_empty() || clean.starts_with('#') {
            return;
        }
        if clean.starts_with("http://") || clean.starts_with("https://") {
            self.record_resource(
                ResourceKind::Url,
                clean,
                false,
                SemanticProvenance::Explicit,
                start,
                end,
            );
            return;
        }
        let norm = clean.trim_start_matches("./");
        let exists = self.sibling_set.contains(norm);
        let kind = classify_path_resource_kind(norm);
        self.record_resource(
            kind,
            clean,
            exists,
            SemanticProvenance::Explicit,
            start,
            end,
        );
        if exists && is_markdown_path(norm) {
            let span = self.make_span(start, end);
            self.push_ambiguity(
                format!("delegacion_externa:{norm}"),
                format!("El flujo delega instrucciones adicionales en el archivo hermano '{norm}'"),
                true,
                span,
            );
        }
    }

    fn scan_text_for_resources(&mut self, text: &str, start: usize, end: usize) {
        for raw_word in text.split_whitespace() {
            let w = raw_word.trim_matches(|c: char| {
                matches!(
                    c,
                    '`' | ',' | '.' | ';' | ':' | '(' | ')' | '[' | ']' | '"' | '\''
                )
            });
            if w.is_empty() {
                continue;
            }
            let norm = w.trim_start_matches("./");
            if self.sibling_set.contains(norm) {
                let kind = classify_path_resource_kind(norm);
                self.record_resource(kind, norm, true, SemanticProvenance::Explicit, start, end);
                if is_markdown_path(norm) {
                    let span = self.make_span(start, end);
                    self.push_ambiguity(
                        format!("delegacion_externa:{norm}"),
                        format!("Referencia a instrucciones externas en '{norm}'"),
                        true,
                        span,
                    );
                }
            }
        }
    }

    fn scan_code_for_resources(
        &mut self,
        lang: Option<&str>,
        code: &str,
        start: usize,
        end: usize,
    ) {
        for line in code.lines() {
            let trimmed = line.trim();
            // Referencias a scripts/archivos hermanos incluso en comentarios (`# Run: scripts/build_b_matrix.py`)
            for tok in trimmed.split_whitespace() {
                let clean = tok.trim_matches(|c: char| {
                    matches!(c, '"' | '\'' | ',' | ';' | '(' | ')' | '`' | ':')
                });
                let norm = clean.trim_start_matches("./");
                if self.sibling_set.contains(norm) {
                    let kind = classify_path_resource_kind(norm);
                    self.record_resource(
                        kind,
                        norm,
                        true,
                        SemanticProvenance::Explicit,
                        start,
                        end,
                    );
                }
            }

            if trimmed.starts_with('#') {
                continue;
            }
            if matches!(lang, Some("python" | "py")) {
                if let Some(rest) = trimmed
                    .strip_prefix("import ")
                    .or_else(|| trimmed.strip_prefix("from "))
                {
                    if let Some(mod_name) = rest.split([' ', '.', ',']).next() {
                        if KNOWN_PYTHON_LIBS.contains(&mod_name) {
                            self.record_resource(
                                ResourceKind::Tool,
                                mod_name,
                                false,
                                SemanticProvenance::Explicit,
                                start,
                                end,
                            );
                        }
                    }
                }
            } else if matches!(lang, Some("bash" | "sh" | "shell")) {
                if let Some(cmd) = trimmed.split_whitespace().next() {
                    if KNOWN_CLI_COMMANDS.contains(&cmd) {
                        self.record_resource(
                            ResourceKind::Command,
                            cmd,
                            false,
                            SemanticProvenance::Explicit,
                            start,
                            end,
                        );
                    }
                }
            }
        }
    }

    fn record_resource(
        &mut self,
        kind: ResourceKind,
        target: &str,
        exists: bool,
        provenance: SemanticProvenance,
        start: usize,
        end: usize,
    ) {
        let key = (format!("{kind:?}"), target.to_string());
        if self.seen_resources.insert(key) {
            self.resources.push(ResourceReference {
                kind,
                target: target.to_string(),
                exists_in_skill_dir: exists,
                provenance,
                span: self.make_span(start, end),
            });
        }
    }

    fn push_instruction(
        &mut self,
        kind: InstructionKind,
        nature: OperationNature,
        text: String,
        code_language: Option<String>,
        provenance: SemanticProvenance,
        span: SourceSpan,
    ) {
        let order = self.instructions.len() + 1;
        self.instructions.push(SemanticInstruction {
            id: format!("inst_{order}"),
            section_path: self.section_path(),
            order,
            kind,
            nature,
            text,
            code_language,
            provenance,
            span,
        });
    }

    fn push_constraint(
        &mut self,
        kind: ConstraintKind,
        scope: ConstraintScope,
        text: &str,
        provenance: SemanticProvenance,
        span: SourceSpan,
    ) {
        let id = format!("cons_{}", self.constraints.len() + 1);
        self.constraints.push(Constraint {
            id,
            kind,
            scope,
            text: text.to_string(),
            affected_effects: infer_affected_effects(text),
            provenance,
            span,
        });
    }

    fn push_control_flow(
        &mut self,
        kind: ControlFlowKind,
        text: &str,
        provenance: SemanticProvenance,
        span: SourceSpan,
    ) {
        let id = format!("cf_{}", self.control_flow.len() + 1);
        self.control_flow.push(ControlFlowHint {
            id,
            kind,
            condition_or_trigger: truncate_excerpt(text, 180),
            section_path: self.section_path(),
            provenance,
            span,
        });
    }

    fn push_ambiguity(
        &mut self,
        dedup_key: String,
        reason: String,
        needs_neural_resolution: bool,
        span: SourceSpan,
    ) {
        if self.seen_ambiguities.insert(dedup_key) {
            let id = format!("amb_{}", self.ambiguities.len() + 1);
            self.ambiguities.push(Ambiguity {
                id,
                reason,
                needs_neural_resolution,
                span,
            });
        }
    }

    fn detect_text_ambiguities(&mut self, text: &str, nature: OperationNature, span: &SourceSpan) {
        let low = text.to_ascii_lowercase();
        let open_cues = [
            (
                "substantive feedback",
                "juicio semántico abierto sobre feedback sustantivo",
            ),
            (
                "intelligently",
                "criterio semántico abierto ('intelligently')",
            ),
            (
                "smart decisions",
                "decisión semántica abierta ('smart decisions')",
            ),
            ("complex task", "umbral subjetivo de 'tarea compleja'"),
            (
                "major decisions",
                "umbral subjetivo de 'decisión importante'",
            ),
            ("ambiguous", "gestión explícita de casos ambiguos"),
            (
                "inconsistenc",
                "análisis semántico abierto de inconsistencias",
            ),
        ];
        for (cue, desc) in open_cues {
            if low.contains(cue) {
                self.push_ambiguity(
                    format!("open_semantic:{cue}"),
                    format!("Operación semántica abierta ({desc}) requiere resolución Nivel 3 o política explícita"),
                    true,
                    span.clone(),
                );
            }
        }
        if low.contains("ask for confirmation")
            || low.contains("confirm before")
            || low.contains("escalate to user")
            || low.contains("clarifying questions")
        {
            self.push_ambiguity(
                "human_approval_gate".to_string(),
                "Interacción o aprobación humana requerida en tiempo de ejecución".to_string(),
                false,
                span.clone(),
            );
        }
        if nature == OperationNature::Unknown && text.len() > 80 {
            self.push_ambiguity(
                format!("unknown_nature:L{}", span.start_line),
                format!(
                    "Naturaleza operativa indeterminada en línea {}; requiere análisis Nivel 3",
                    span.start_line
                ),
                true,
                span.clone(),
            );
        }
    }

    fn finalize(
        mut self,
        path: &Path,
        fallback_skill_id: &str,
        sibling_files: &[String],
    ) -> SemanticSkillModel {
        // Parsear frontmatter YAML simple si existe
        if let Some((raw, fm_start, fm_end)) = self.frontmatter_raw.take() {
            let span = self.make_span(fm_start, fm_end);
            parse_simple_frontmatter(
                &raw,
                &mut self.frontmatter,
                &mut self.declared_allowed_tools,
            );
            if let Some(desc) = self.frontmatter.get("description").cloned() {
                self.objectives.insert(
                    0,
                    Objective {
                        id: "obj_0".to_string(),
                        text: desc,
                        provenance: SemanticProvenance::Explicit,
                        span: span.clone(),
                    },
                );
            }
            if raw.contains("hooks:") || raw.contains("${CLAUDE_PLUGIN_ROOT}") {
                self.push_ambiguity(
                    "harness_hooks".to_string(),
                    "El frontmatter declara hooks o variables específicas de harness (${CLAUDE_PLUGIN_ROOT})".to_string(),
                    true,
                    span,
                );
            }
        }

        // Comprobar si falta contrato explícito de entrada/salida
        let has_explicit_io = self.content.to_ascii_lowercase().contains("output format")
            || self.content.to_ascii_lowercase().contains("input")
                && self.content.to_ascii_lowercase().contains("output");
        if !has_explicit_io {
            let span = self.make_span(0, self.content.len().min(120));
            self.push_ambiguity(
                "missing_io_contract".to_string(),
                "No se declara un esquema explícito de entrada/salida; estilo guía o toolkit"
                    .to_string(),
                true,
                span,
            );
        }

        let skill_id = self
            .frontmatter
            .get("name")
            .cloned()
            .filter(|s| !s.is_empty())
            .unwrap_or_else(|| fallback_skill_id.to_string());

        let summary = self.build_summary();

        SemanticSkillModel {
            schema_version: SEMANTIC_SCHEMA_VERSION.to_string(),
            analyzer_level: "level1_structural_and_level2_local".to_string(),
            source: SkillSource {
                path: path.to_path_buf(),
                skill_id,
                sha256: sha256::hex(self.content.as_bytes()),
                title: self.title,
                frontmatter: self.frontmatter,
                declared_allowed_tools: self.declared_allowed_tools,
                sibling_files: sibling_files.to_vec(),
            },
            objectives: self.objectives,
            instructions: self.instructions,
            constraints: self.constraints,
            control_flow: self.control_flow,
            resources: self.resources,
            ambiguities: self.ambiguities,
            summary,
        }
    }

    fn build_summary(&self) -> AnalysisSummary {
        AnalysisSummary {
            total_sections: self.total_sections,
            operational_instructions: self
                .instructions
                .iter()
                .filter(|i| i.kind == InstructionKind::Operational)
                .count(),
            example_blocks: self
                .instructions
                .iter()
                .filter(|i| i.kind == InstructionKind::Example)
                .count(),
            documentation_blocks: self
                .instructions
                .iter()
                .filter(|i| i.kind == InstructionKind::Documentation)
                .count(),
            global_constraints: self
                .constraints
                .iter()
                .filter(|c| c.scope == ConstraintScope::Global)
                .count(),
            local_constraints: self
                .constraints
                .iter()
                .filter(|c| c.scope == ConstraintScope::Local)
                .count(),
            control_flow_hints: self.control_flow.len(),
            resources_found: self.resources.len(),
            existing_sibling_resources: self
                .resources
                .iter()
                .filter(|r| r.exists_in_skill_dir)
                .count(),
            ambiguities: self.ambiguities.len(),
            neural_resolution_required: self.ambiguities.iter().any(|a| a.needs_neural_resolution),
        }
    }
}

fn parse_simple_frontmatter(
    raw: &str,
    map: &mut BTreeMap<String, String>,
    allowed_tools: &mut Vec<String>,
) {
    let mut in_allowed_tools = false;
    for line in raw.lines() {
        let trimmed = line.trim();
        if trimmed.is_empty() || trimmed.starts_with('#') {
            continue;
        }
        if in_allowed_tools {
            if let Some(item) = trimmed.strip_prefix("- ") {
                allowed_tools.push(item.trim().trim_matches('"').trim_matches('\'').to_string());
                continue;
            }
            if !line.starts_with(' ') && !line.starts_with('\t') {
                in_allowed_tools = false;
            } else {
                continue;
            }
        }
        if !line.starts_with(' ') && !line.starts_with('\t') {
            if let Some((k, v)) = trimmed.split_once(':') {
                let key = k.trim().to_string();
                let val = v.trim().trim_matches('"').trim_matches('\'').to_string();
                if key == "allowed-tools" && val.is_empty() {
                    in_allowed_tools = true;
                } else if !val.is_empty() {
                    map.insert(key, val);
                }
            }
        }
    }
}

fn classify_section_kind(section_path: &[String]) -> InstructionKind {
    for title in section_path {
        let low = title.to_ascii_lowercase();
        if low.contains("example") {
            return InstructionKind::Example;
        }
    }
    for title in section_path.iter().rev() {
        let low = title.to_ascii_lowercase();
        if low.contains("instruction")
            || low.contains("procedure")
            || low.contains("step ")
            || low.contains("quick start")
            || low.contains("critical rules")
            || low.contains("error protocol")
            || low.contains("output format")
            || low.contains("anti-pattern")
            || low.contains("common patterns")
            || low.contains("common tasks")
            || low.contains("calculation")
            || low.contains("limits")
            || low.contains("mapping")
            || low.contains("matrix")
        {
            return InstructionKind::Operational;
        }
        if low.contains("overview")
            || low.contains("why use")
            || low.contains("when to use")
            || low.contains("related use")
            || low.contains("what this skill does")
            || low.contains("pro tips")
            || low.contains("best practices")
            || low.contains("next steps")
            || low.contains("advanced topics")
            || low.contains("failure modes")
        {
            return InstructionKind::Documentation;
        }
    }
    InstructionKind::Documentation
}

fn detect_constraint(
    text: &str,
    section_path: &[String],
) -> Option<(ConstraintKind, ConstraintScope)> {
    let low = text.to_ascii_lowercase();
    let in_global_section = section_path.iter().any(|s| {
        let sl = s.to_ascii_lowercase();
        sl.contains("critical rules")
            || sl.contains("anti-pattern")
            || sl.contains("do not")
            || sl.contains("important")
    });

    let prohibition_cues = [
        "never ",
        "do not ",
        "don't ",
        "must not ",
        "avoid ",
        "no modifiques",
        "not sufficient",
        "read-only",
        "without deleting",
    ];
    let mandatory_cues = [
        "always ",
        "must ",
        "required",
        "non-negotiable",
        "enforce ",
        "only if ",
        "confirm before",
        "preserve original",
        "log all ",
    ];
    let preference_cues = ["prefer ", "recommended", "instead of ", "should "];

    let kind = if prohibition_cues.iter().any(|c| low.contains(c)) {
        ConstraintKind::Prohibition
    } else if mandatory_cues.iter().any(|c| low.contains(c)) {
        ConstraintKind::Mandatory
    } else if preference_cues.iter().any(|c| low.contains(c)) {
        ConstraintKind::Preference
    } else {
        return None;
    };

    let scope = if in_global_section
        || low.contains("always ")
        || low.contains("never ")
        || low.contains("all ")
        || low.contains("anything")
        || low.contains("no modifiques")
        || low.contains("original")
    {
        ConstraintScope::Global
    } else {
        ConstraintScope::Local
    };
    Some((kind, scope))
}

fn detect_control_flow(text: &str) -> Option<ControlFlowKind> {
    let low = text.to_ascii_lowercase();
    if low.contains("error")
        || low.contains("fail")
        || low.contains("fallback")
        || low.contains("escalate")
        || low.contains("unexpected")
        || low.contains("3-strike")
    {
        return Some(ControlFlowKind::ExceptionHandling);
    }
    if low.contains("for each ") || low.contains("every ") || low.contains("para cada ") {
        return Some(ControlFlowKind::Iteration);
    }
    if low.starts_with("if ")
        || low.contains(" if ")
        || low.starts_with("when ")
        || low.contains(" when ")
        || low.contains("unless ")
        || low.starts_with("si ")
        || low.contains(" si ")
    {
        return Some(ControlFlowKind::Conditional);
    }
    None
}

fn looks_like_operational_step(text: &str) -> bool {
    let low = text.to_ascii_lowercase();
    let verbs = [
        "extract",
        "build",
        "create",
        "calculate",
        "compute",
        "find",
        "check",
        "validate",
        "normalize",
        "filter",
        "select",
        "move",
        "rename",
        "merge",
        "split",
        "generate",
        "return",
        "lee ",
        "extrae ",
        "comprueba ",
        "genera ",
        "analiza ",
    ];
    verbs.iter().any(|v| low.contains(v))
}

fn classify_operation_nature(text: &str) -> OperationNature {
    let low = text.to_ascii_lowercase();
    let decide_cues = [
        "decide",
        "choose",
        "select",
        "classify",
        "filter",
        "grounding",
        "check if",
        "comprueba",
        "approve",
        "aprobación",
        "confirm",
        "recommend",
        "identify",
        "detect",
        "disambiguat",
        "match",
        "rank",
    ];
    let generate_cues = [
        "generate",
        "genera",
        "create a",
        "create `",
        "propose",
        "summarize",
        "summary",
        "report",
        "informe",
        "draft",
        "write ",
        "redact",
    ];
    let execute_cues = [
        "extract",
        "extrae",
        "calculate",
        "compute",
        "build ",
        "map ",
        "normalize",
        "parse",
        "read ",
        "lee ",
        "load ",
        "merge",
        "split",
        "rotate",
        "move ",
        "rename ",
        "validate",
        "deduplicat",
        "de-duplicate",
        "enforce",
        "run ",
    ];

    if decide_cues.iter().any(|c| low.contains(c)) {
        OperationNature::Decide
    } else if generate_cues.iter().any(|c| low.contains(c)) {
        OperationNature::Generate
    } else if execute_cues.iter().any(|c| low.contains(c)) {
        OperationNature::Execute
    } else {
        OperationNature::Unknown
    }
}

fn infer_affected_effects(text: &str) -> Vec<Effect> {
    let low = text.to_ascii_lowercase();
    let mut effects = BTreeSet::new();
    if low.contains("delete")
        || low.contains("modify")
        || low.contains("modifiques")
        || low.contains("move")
        || low.contains("rename")
        || low.contains("write")
        || low.contains("create")
        || low.contains("original")
    {
        effects.insert(Effect::ModifyInput);
    }
    if low.contains("output") || low.contains("report") || low.contains("informe") {
        effects.insert(Effect::WriteOutput);
    }
    if low.contains("read") || low.contains("lee") || low.contains("file") || low.contains("oracle")
    {
        effects.insert(Effect::ReadTask);
    }
    if low.contains("network") || low.contains("api") || low.contains("http") || low.contains("web")
    {
        effects.insert(Effect::Network);
    }
    effects.into_iter().collect()
}

fn classify_path_resource_kind(path: &str) -> ResourceKind {
    if Path::new(path)
        .extension()
        .is_some_and(|e| e.eq_ignore_ascii_case("py") || e.eq_ignore_ascii_case("sh"))
    {
        ResourceKind::Script
    } else {
        ResourceKind::File
    }
}

fn is_markdown_path(path: &str) -> bool {
    Path::new(path)
        .extension()
        .is_some_and(|e| e.eq_ignore_ascii_case("md"))
}

fn looks_like_file_path(token: &str) -> bool {
    let exts = [
        "py", "sh", "md", "json", "yaml", "yml", "csv", "xlsx", "pdf", "docx", "pptx", "txt",
    ];
    Path::new(token)
        .extension()
        .and_then(|e| e.to_str())
        .is_some_and(|ext| exts.iter().any(|k| ext.eq_ignore_ascii_case(k)))
}

fn collect_sibling_files(dir: &Path) -> Vec<String> {
    let Ok(canon_root) = fs::canonicalize(dir) else {
        return Vec::new();
    };
    let mut out = Vec::new();
    collect_siblings_rec(&canon_root, &canon_root, &mut out);
    out.sort();
    out
}

fn collect_siblings_rec(root: &Path, cur: &Path, out: &mut Vec<String>) {
    let Ok(entries) = fs::read_dir(cur) else {
        return;
    };
    for entry in entries.flatten() {
        let p = entry.path();
        let name = entry.file_name();
        let name_s = name.to_string_lossy();
        if name_s == ".git"
            || name_s == "__pycache__"
            || name_s == ".skillc"
            || name_s == "compiled"
        {
            continue;
        }
        // Nunca seguir enlaces simbólicos (evita escapes de directorio y ciclos)
        let Ok(meta) = fs::symlink_metadata(&p) else {
            continue;
        };
        if meta.file_type().is_symlink() {
            continue;
        }
        if meta.is_dir() {
            collect_siblings_rec(root, &p, out);
        } else if meta.is_file() {
            if let Ok(canon) = fs::canonicalize(&p) {
                if let Ok(rel) = canon.strip_prefix(root) {
                    let norm = rel.to_string_lossy().replace('\\', "/");
                    if norm != "SKILL.md" {
                        out.push(norm);
                    }
                }
            }
        }
    }
}

fn compute_line_starts(content: &str) -> Vec<usize> {
    let mut starts = vec![0usize];
    for (idx, b) in content.bytes().enumerate() {
        if b == b'\n' {
            starts.push(idx + 1);
        }
    }
    starts
}

fn byte_to_line(line_starts: &[usize], byte_idx: usize) -> usize {
    match line_starts.binary_search(&byte_idx) {
        Ok(i) => i + 1,
        Err(i) => i,
    }
}

fn collapse_ws(s: &str) -> String {
    s.split_whitespace().collect::<Vec<_>>().join(" ")
}

fn truncate_excerpt(s: &str, max_chars: usize) -> String {
    let clean = collapse_ws(s);
    if clean.chars().count() <= max_chars {
        clean
    } else {
        let mut out: String = clean.chars().take(max_chars.saturating_sub(1)).collect();
        out.push('…');
        out
    }
}
