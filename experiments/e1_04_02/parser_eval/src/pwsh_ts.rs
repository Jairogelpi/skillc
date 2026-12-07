//! tree-sitter-powershell (gramática comunitaria de Airbus CERT): candidato portátil frente al parser oficial.

use std::time::Instant;

use serde_json::{Value, json};
use tree_sitter::{Node, Parser};

use crate::micros;
use crate::tree::{health, text};

const TEXTUAL: &[&str] = &[
    "expandable_string_literal",
    "verbatim_string_characters",
    "verbatim_here_string_characters",
    "expandable_here_string_literal",
    "comment",
    "generic_token",
    "simple_name",
    "type_name",
];

pub fn new_parser() -> Parser {
    let mut parser = Parser::new();
    parser
        .set_language(&tree_sitter_powershell::LANGUAGE.into())
        .expect("gramática PowerShell");
    parser
}

pub fn analyze(parser: &mut Parser, src: &str) -> Value {
    let start = Instant::now();
    let tree = parser
        .parse(src, None)
        .expect("tree-sitter devuelve un árbol");
    let parse_us = micros(start);
    let root = tree.root_node();
    let mut commands = Vec::new();
    collect_commands(root, src, &mut commands);
    json!({"parse_us": parse_us, "health": health(root, src, TEXTUAL), "commands": commands})
}

/// Nombres de comando en orden de aparición (`Get-Content`, `rg`, `& $exe`...).
fn collect_commands(node: Node, src: &str, out: &mut Vec<String>) {
    if node.kind() == "command"
        && let Some(name) = node.child_by_field_name("command_name")
    {
        out.push(text(name, src).to_string());
    }
    let mut cursor = node.walk();
    for child in node.children(&mut cursor) {
        collect_commands(child, src, out);
    }
}
