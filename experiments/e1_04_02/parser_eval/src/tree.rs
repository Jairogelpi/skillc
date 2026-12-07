//! Utilidades comunes para árboles de tree-sitter.

use std::collections::BTreeMap;

use serde::Serialize;
use tree_sitter::Node;

/// Diagnóstico de calidad del árbol, independiente de la gramática.
#[derive(Debug, Default, Serialize)]
pub struct TreeHealth {
    /// `root.has_error()`: hay nodos ERROR o MISSING.
    pub has_error: bool,
    pub error_nodes: usize,
    pub missing_nodes: usize,
    /// Bytes no blancos del texto que ningún nodo cubre: tokens descartados en silencio.
    pub uncovered_bytes: usize,
    pub uncovered_samples: Vec<String>,
    /// Número de nodos con nombre por tipo (para medir qué construcciones aparecen).
    pub kinds: BTreeMap<String, usize>,
    /// Número de tokens anónimos por tipo: operadores (`&&`, `|`, `;`, `&`) y palabras clave (`do`, `fi`).
    /// Distinguen variantes que los nodos con nombre no separan (p. ej. `&&` frente a `||` en una `list`).
    pub tokens: BTreeMap<String, usize>,
    /// Profundidad máxima de nodos con nombre (raíz = 0): cota para diseñar tipos recursivos.
    pub max_depth: usize,
}

/// Recorre el árbol y calcula `TreeHealth`. `textual` son tipos de nodo cuyo rango completo es texto
/// (p. ej. el cuerpo de un heredoc), aunque sus hijos no lo cubran entero.
pub fn health(root: Node, src: &str, textual: &[&str]) -> TreeHealth {
    let mut h = TreeHealth {
        has_error: root.has_error(),
        ..TreeHealth::default()
    };
    let mut covered = vec![false; src.len()];
    let mut stack = vec![(root, 0usize)];
    while let Some((node, depth)) = stack.pop() {
        if node.is_error() {
            h.error_nodes += 1;
        }
        if node.is_missing() {
            h.missing_nodes += 1;
        }
        if node.is_named() {
            *h.kinds.entry(node.kind().to_string()).or_default() += 1;
            h.max_depth = h.max_depth.max(depth);
        } else if !node.is_missing() {
            *h.tokens.entry(node.kind().to_string()).or_default() += 1;
        }
        if node.child_count() == 0 || textual.contains(&node.kind()) || node.is_error() {
            for c in &mut covered[node.byte_range()] {
                *c = true;
            }
        }
        let mut cursor = node.walk();
        let child_depth = depth + usize::from(node.is_named());
        stack.extend(node.children(&mut cursor).map(|c| (c, child_depth)));
    }
    // Bytes sin cubrir que no sean blancos ni continuaciones de línea (`\` + salto).
    let bytes = src.as_bytes();
    let mut i = 0;
    while i < bytes.len() {
        let ws = bytes[i].is_ascii_whitespace();
        let continuation = bytes[i] == b'\\' && bytes.get(i + 1) == Some(&b'\n');
        if !covered[i] && !ws && !continuation {
            let start = i;
            while i < bytes.len() && !covered[i] && !bytes[i].is_ascii_whitespace() {
                i += 1;
            }
            h.uncovered_bytes += i - start;
            if h.uncovered_samples.len() < 3 {
                let from = floor_char(src, start.saturating_sub(25));
                let to = ceil_char(src, (i + 25).min(src.len()));
                h.uncovered_samples.push(format!(
                    "{}⟦{}⟧{}",
                    &src[from..start],
                    &src[start..i],
                    &src[i..to]
                ));
            }
        } else {
            i += 1;
        }
    }
    h
}

fn floor_char(s: &str, mut i: usize) -> usize {
    while !s.is_char_boundary(i) {
        i -= 1;
    }
    i
}

fn ceil_char(s: &str, mut i: usize) -> usize {
    while !s.is_char_boundary(i) {
        i += 1;
    }
    i
}

pub fn text<'a>(node: Node, src: &'a str) -> &'a str {
    &src[node.byte_range()]
}

/// Imprime el árbol con los nombres de campo (inspección manual).
pub fn dump(node: Node, src: &str, depth: usize) {
    let short: String = text(node, src)
        .chars()
        .take(60)
        .collect::<String>()
        .replace('\n', "\\n");
    println!("{}{} {:?}", "  ".repeat(depth), node.kind(), short);
    let mut cursor = node.walk();
    for (i, child) in node.children(&mut cursor).enumerate() {
        if let Some(name) = node.field_name_for_child(u32::try_from(i).unwrap_or(u32::MAX)) {
            print!("{}[{name}] ", "  ".repeat(depth + 1));
        }
        dump(child, src, depth + 1);
    }
}
