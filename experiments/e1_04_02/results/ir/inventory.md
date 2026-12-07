# E1.04.02.03.01 — Inventario de construcciones para la IR sintáctica

Generado por `experiments/e1_04_02/ir_inventory.py`. Cuenta en cuántas invocaciones recuperables aparece cada tipo de nodo de tree-sitter y a qué concepto de la IR se asigna.

## Bash (n = 2141 invocaciones recuperables)

| Nodo | Invocaciones | Concepto de la IR |
| :--- | --: | :--- |
| `program` | 2141 | Layer.root (Sequence) |
| `command` | 2140 | Command |
| `command_name` | 2140 | Command.words[0] |
| `word` | 2140 | WordPart::Literal |
| `redirected_statement` | 1076 | Redirection (se adjunta a Command/Compound) |
| `heredoc_body` | 893 | Heredoc.body (rango) |
| `heredoc_end` | 893 | Heredoc.delimiter |
| `heredoc_redirect` | 893 | Redirection(Heredoc) |
| `heredoc_start` | 893 | Heredoc.delimiter |
| `string` | 635 | WordPart (Quoting::Double) |
| `string_content` | 623 | WordPart::Literal (Quoting::Double) |
| `file_redirect` | 509 | Redirection |
| `list` | 463 | AndOr |
| `number` | 323 | WordPart::Literal |
| `pipeline` | 266 | Pipeline |
| `raw_string` | 174 | WordPart::Literal (Quoting::Single) |
| `file_descriptor` | 146 | Redirection.fd |
| `variable_name` | 51 | WordPart::Parameter.name |
| `simple_expansion` | 50 | WordPart::Parameter |
| `do_group` | 48 | Compound.clauses (Body) |
| `for_statement` | 46 | Compound(For) |
| `concatenation` | 28 | Word (varias partes) |
| `command_substitution` | 26 | WordPart::CommandSubstitution |
| `variable_assignment` | 12 | Assignment |
| `if_statement` | 8 | Compound(If) |
| `expansion` | 7 | WordPart::Parameter |
| `regex` | 7 | WordPart::Literal (en `[[ … ]]`) |
| `test_command` | 7 | Command (`[[ … ]]` como predicado) |
| `test_operator` | 6 | WordPart::Literal (en `[[ … ]]`) |
| `unary_expression` | 6 | Word (en `[[ … ]]`) |
| `ansi_c_string` | 4 | WordPart::Literal (Quoting::AnsiC) |
| `while_statement` | 4 | Compound(While) |
| `case_item` | 3 | Compound.clauses (CaseArm) |
| `case_statement` | 3 | Compound(Case) |
| `extglob_pattern` | 3 | WordPart::Glob |
| `else_clause` | 3 | Compound.clauses (Else) |
| `comment` | 2 | trivia (se descarta: sin efecto) |
| `declaration_command` | 1 | Command (export/declare/local) |
| `binary_expression` | 1 | Word (en `[[ … ]]`) |
| `elif_clause` | 1 | Compound.clauses (Condition + Body) |
| `compound_statement` | 1 | Compound(Brace) |
| `special_variable_name` | 1 | WordPart::Parameter.name |

**Operadores** (apariciones totales): `&&` 692, `||` 45, `|` 448, `|&` 0, `;` 382, `&` 0, `!` 0, `;;` 3, `&>` 0, `&>>` 0, `>|` 0, `<&` 0, `>&` 126, `<>` 0, `<<-` 0, `<<<` 0

**Profundidad máxima** de nodos con nombre por invocación: 1: 1, 3: 688, 4: 1102, 5: 184, 6: 85, 7: 33, 8: 12, 9: 12, 10: 9, 11: 5, 12: 2, 13: 1, 14: 1, 15: 1, 16: 1, 17: 2, 21: 1, 24: 1

## PowerShell (tree-sitter-powershell, n = 75: 67 scripts + 8 fixtures)

| Nodo | Invocaciones | Concepto de la IR |
| :--- | --: | :--- |
| `command` | 75 | Command |
| `command_argument_sep` | 75 | (separador) |
| `command_elements` | 75 | Command.words |
| `command_name` | 75 | Command.words[0] |
| `pipeline` | 75 | Pipeline |
| `pipeline_chain` | 75 | Pipeline (PowerShell 7 `&&`/`||` → AndOr; en 5.1 un solo elemento) |
| `program` | 75 | Layer.root (Sequence) |
| `statement_list` | 75 | Sequence |
| `command_parameter` | 73 | WordPart::Literal (`-Nombre`) |
| `array_literal_expression` | 57 | Word (argumento) |
| `string_literal` | 57 | WordPart::Literal |
| `unary_expression` | 57 | Word (argumento) |
| `verbatim_string_characters` | 57 | WordPart::Literal (Quoting::Single) |
| `generic_token` | 47 | WordPart::Literal |
| `empty_statement` | 12 | (nada: `;` sobrante) |
| `decimal_integer_literal` | 4 | WordPart::Literal |
| `integer_literal` | 4 | WordPart::Literal |
| `additive_expression` | 3 | Expression |
| `assignement_operator` | 3 | Expression |
| `assignment_expression` | 3 | Expression |
| `bitwise_expression` | 3 | Expression |
| `comparison_expression` | 3 | Expression |
| `format_expression` | 3 | Expression |
| `left_assignment_expression` | 3 | Expression |
| `logical_expression` | 3 | Expression |
| `member_access` | 3 | Expression |
| `member_name` | 3 | Expression |
| `multiplicative_expression` | 3 | Expression |
| `range_expression` | 3 | Expression |
| `simple_name` | 3 | Expression |
| `statement_block` | 3 | Compound.clauses |
| `variable` | 3 | WordPart::Parameter |
| `array_expression` | 2 | WordPart::CommandSubstitution (`@( )`) |
| `foreach_statement` | 2 | Compound(For) |
| `format_operator` | 2 | Expression |
| `post_increment_expression` | 2 | Expression |
| `script_block` | 2 | WordPart::Block |
| `script_block_body` | 2 | WordPart::Block.body |
| `script_block_expression` | 2 | WordPart::Block |
| `additive_argument_expression` | 1 | Expression |
| `argument_expression` | 1 | Expression |
| `argument_expression_list` | 1 | Expression |
| `argument_list` | 1 | Expression |
| `bitwise_argument_expression` | 1 | Expression |
| `cast_expression` | 1 | Expression |
| `comparison_argument_expression` | 1 | Expression |
| `comparison_operator` | 1 | Expression |
| `expression_with_unary_operator` | 1 | Expression |
| `flow_control_statement` | 1 | Command (break/continue/return/exit) |
| `format_argument_expression` | 1 | Expression |
| `if_statement` | 1 | Compound(If) |
| `invokation_expression` | 1 | Expression (llamada a método: posible efecto) |
| `logical_argument_expression` | 1 | Expression |
| `multiplicative_argument_expression` | 1 | Expression |
| `parenthesized_expression` | 1 | WordPart::CommandSubstitution |
| `range_argument_expression` | 1 | Expression |
| `type_identifier` | 1 | Expression |
| `type_literal` | 1 | Expression |
| `type_name` | 1 | Expression |
| `type_spec` | 1 | Expression |

## tree-sitter nativo en Windows GNU frente a Docker Linux

- `bash_out`: resultado idéntico (sin latencias) en **2222/2222** entradas.
- `pwsh_ts_out`: resultado idéntico (sin latencias) en **82/82** entradas.

Tipos sin asignar (bash): ninguno.
Tipos sin asignar (powershell): ninguno.
