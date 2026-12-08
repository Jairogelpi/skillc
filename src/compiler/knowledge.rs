//! Conocimiento de la tarea, **solo con cita** (heurística específica de la tarea, declarada).
//!
//! La propiedad de precios marginales necesita saber dónde está la demanda en los datos, cómo se identifica cada
//! nudo, cómo se definen los precios y en qué campos de la salida están. El compilador no lo «sabe»: lo activa
//! solo si encuentra en las entradas, **literalmente**, cada una de estas citas. Sin los SKILL.md (ablación C1−S),
//! las citas de los SKILL.md faltan y la propiedad queda desactivada por construcción.
//!
//! El texto de las citas se escribió leyendo los SKILL.md y `task.md` de la tarea: es una heurística adaptada a
//! esta tarea (instrucción 9), no un mecanismo genérico.

use serde::{Deserialize, Serialize};

/// Dónde se busca una cita.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Source {
    Skills,
    Task,
}

/// (identificador, fuente, texto exacto, qué justifica)
pub const REQUIREMENTS: &[(&str, Source, &str, &str)] = &[
    (
        "price_definition",
        Source::Skills,
        "marginal cost of serving one additional MW of load",
        "el precio de un nudo es la derivada del coste respecto a su demanda",
    ),
    (
        "demand_column",
        Source::Skills,
        "Column 2 = Pd",
        "la demanda de cada nudo es la columna 2 de `bus`",
    ),
    (
        "bus_id_column",
        Source::Skills,
        "int(buses[i, 0])",
        "el identificador de cada nudo es la columna 0 de `bus`",
    ),
    (
        "branch_from_column",
        Source::Skills,
        "int(br[0])",
        "un extremo de cada línea es la columna 0 de `branch`",
    ),
    (
        "branch_to_column",
        Source::Skills,
        "int(br[1])",
        "el otro extremo es la columna 1 de `branch`",
    ),
    (
        "reserve_requirement_key",
        Source::Skills,
        "data['reserve_requirement']",
        "el requisito de reserva es la clave `reserve_requirement`",
    ),
    (
        "reserve_price_field",
        Source::Task,
        "reserve_mcp_dollars_per_MWh",
        "precio de la reserva en la salida",
    ),
    (
        "cost_field",
        Source::Task,
        "total_cost_dollars_per_hour",
        "coste total de cada escenario en la salida",
    ),
    (
        "price_list_field",
        Source::Task,
        "\"lmp_by_bus\"",
        "lista de precios por nudo en la salida",
    ),
    (
        "price_value_field",
        Source::Task,
        "\"lmp_dollars_per_MWh\"",
        "valor del precio en cada entrada de la lista",
    ),
];

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Citation {
    pub id: String,
    pub source: String,
    pub line: usize,
    pub quote: String,
    pub justifies: String,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct Knowledge {
    pub citations: Vec<Citation>,
    pub missing: Vec<String>,
}

impl Knowledge {
    #[must_use]
    pub fn has(&self, ids: &[&str]) -> bool {
        ids.iter()
            .all(|id| self.citations.iter().any(|c| c.id == *id))
    }
}

/// Busca las citas. `skills`: (ruta, contenido) de cada SKILL.md disponible.
#[must_use]
pub fn gather(task: &str, skills: &[(String, String)]) -> Knowledge {
    let mut k = Knowledge::default();
    let task_doc = [("task.md".to_owned(), task.to_owned())];
    for &(id, source, needle, justifies) in REQUIREMENTS {
        let docs: &[(String, String)] = match source {
            Source::Skills => skills,
            Source::Task => &task_doc,
        };
        let found = docs.iter().find_map(|(path, text)| {
            text.lines()
                .enumerate()
                .find(|(_, l)| l.contains(needle))
                .map(|(i, _)| (path.clone(), i + 1))
        });
        match found {
            Some((path, line)) => k.citations.push(Citation {
                id: id.to_owned(),
                source: path,
                line,
                quote: needle.to_owned(),
                justifies: justifies.to_owned(),
            }),
            None => k.missing.push(id.to_owned()),
        }
    }
    k
}
