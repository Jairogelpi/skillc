//! Parámetros: valores que cambian entre invocaciones y su vínculo, con evidencia, con el código.
//!
//! Dos decisiones **separadas**:
//!
//! - **Exposición** ([`Exposure`]): ¿el valor sale de la petición al invocar, o queda fijo? Un parámetro puede
//!   quedar fijo aunque varíe en las peticiones si no se puede parametrizar con garantías (p. ej. un top-k).
//! - **Vinculación** de cada aparición ([`Occurrence`]): ¿este literal concreto del código **es** el parámetro?
//!   Un `3` puede ser el top-k, el nudo de referencia o un índice de columna. Solo una aparición
//!   [`BindingStatus::Bound`] se sustituye al invocar, y exige evidencia. Las demás conservan su literal: nunca
//!   hay sustitución global de literales.

use std::cmp::Ordering;
use std::fmt;

use serde::{Deserialize, Serialize};

use super::ArtifactId;
use crate::syntax::SourceSpan;

/// Nombre de un parámetro.
///
/// **Newtype** (`struct` de un campo): en memoria es un `String`, pero el compilador de Rust no deja pasar un
/// [`ArtifactId`] donde se espera un `ParameterName`. `#[serde(transparent)]` lo serializa como el `String`.
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(transparent)]
pub struct ParameterName(pub String);

impl fmt::Display for ParameterName {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.0)
    }
}

/// Número racional exacto `num/den`, siempre normalizado (`den > 0`, fracción irreducible).
///
/// Sin `f64` (como [`TraceValue`](crate::value::TraceValue)): `1 + 20/100` debe ser **exactamente** el literal
/// `1.2` del programa para que la evidencia de vinculación sea comprobable. Con la forma normalizada, la
/// igualdad estructural (`#[derive(PartialEq)]`) es la igualdad numérica.
///
/// Los campos son privados: dentro de Rust solo se construye normalizado ([`Rational::new`]). Pero serde
/// **no** pasa por `new`, así que una IR leída de JSON puede traer `6/-5` o `12/10`:
/// [`SkillProgram::validate`](super::SkillProgram::validate) lo comprueba con [`Rational::is_normalized`].
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Rational {
    num: i64,
    den: i64,
}

impl Rational {
    /// `num/den` normalizado; `None` si `den == 0` o si normalizar desborda `i64`.
    #[must_use]
    pub fn new(num: i64, den: i64) -> Option<Self> {
        Self::from_i128(i128::from(num), i128::from(den))
    }

    #[must_use]
    pub fn integer(n: i64) -> Self {
        Self { num: n, den: 1 }
    }

    /// Lee un decimal escrito en código o en una petición: `"20"`, `"1.2"`, `"-0.05"`. Sin exponentes.
    #[must_use]
    pub fn parse_decimal(text: &str) -> Option<Self> {
        let (negative, digits) = match text.strip_prefix('-') {
            Some(rest) => (true, rest),
            None => (false, text),
        };
        let (int, frac) = digits.split_once('.').unwrap_or((digits, ""));
        if int.is_empty() || !int.bytes().chain(frac.bytes()).all(|b| b.is_ascii_digit()) {
            return None;
        }
        let num: i128 = format!("{int}{frac}").parse().ok()?;
        let den = 10_i128.checked_pow(u32::try_from(frac.len()).ok()?)?;
        Self::from_i128(if negative { -num } else { num }, den)
    }

    #[must_use]
    pub fn numerator(self) -> i64 {
        self.num
    }

    #[must_use]
    pub fn denominator(self) -> i64 {
        self.den
    }

    /// ¿Cumple la forma normalizada? (siempre, salvo si viene de deserializar).
    #[must_use]
    pub fn is_normalized(self) -> bool {
        self.den > 0 && gcd(self.num.unsigned_abs(), self.den.unsigned_abs()) == 1
    }

    #[must_use]
    pub fn checked_mul(self, other: Self) -> Option<Self> {
        Self::from_i128(
            i128::from(self.num) * i128::from(other.num),
            i128::from(self.den) * i128::from(other.den),
        )
    }

    #[must_use]
    pub fn checked_add(self, other: Self) -> Option<Self> {
        Self::from_i128(
            i128::from(self.num) * i128::from(other.den)
                + i128::from(other.num) * i128::from(self.den),
            i128::from(self.den) * i128::from(other.den),
        )
    }

    /// Orden numérico. No se implementa [`Ord`] porque solo es correcto para valores normalizados, y uno
    /// deserializado puede no estarlo.
    #[must_use]
    pub fn numeric_cmp(self, other: Self) -> Ordering {
        // a/b <=> c/d  ⇔  a·d·sgn(b·d) <=> c·b·sgn(b·d)
        let sign = i128::from(self.den.signum() * other.den.signum());
        (i128::from(self.num) * i128::from(other.den) * sign)
            .cmp(&(i128::from(other.num) * i128::from(self.den) * sign))
    }

    fn from_i128(num: i128, den: i128) -> Option<Self> {
        if den == 0 {
            return None;
        }
        let g = i128::try_from(gcd_u128(num.unsigned_abs(), den.unsigned_abs())).ok()?;
        let sign = den.signum();
        Some(Self {
            num: i64::try_from(num / g * sign).ok()?,
            den: i64::try_from(den / g * sign).ok()?,
        })
    }
}

impl fmt::Display for Rational {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        if self.den == 1 {
            write!(f, "{}", self.num)
        } else {
            write!(f, "{}/{}", self.num, self.den)
        }
    }
}

fn gcd(a: u64, b: u64) -> u64 {
    if b == 0 { a } else { gcd(b, a % b) }
}

fn gcd_u128(a: u128, b: u128) -> u128 {
    if b == 0 { a } else { gcd_u128(b, a % b) }
}

/// Un valor de parámetro.
///
/// Etiquetado **adyacente** en JSON: `{"type": "number", "value": {"num": 6, "den": 5}}`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "type", content = "value", rename_all = "snake_case")]
pub enum ParamValue {
    Integer(i64),
    Number(Rational),
    Text(String),
    Boolean(bool),
}

impl ParamValue {
    /// El valor como número, si lo es (`Integer(20)` y `Number(20/1)` son el mismo número).
    #[must_use]
    pub fn as_number(&self) -> Option<Rational> {
        match self {
            Self::Integer(n) => Some(Rational::integer(*n)),
            Self::Number(r) => Some(*r),
            Self::Text(_) | Self::Boolean(_) => None,
        }
    }

    /// Igualdad de **valor**: numérica entre números, exacta en lo demás.
    #[must_use]
    pub fn same_value(&self, other: &Self) -> bool {
        match (self.as_number(), other.as_number()) {
            (Some(a), Some(b)) => a.numeric_cmp(b) == Ordering::Equal,
            _ => self == other,
        }
    }
}

/// Tipo de un parámetro, con límites opcionales.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum ParamType {
    Integer {
        min: Option<i64>,
        max: Option<i64>,
    },
    Number {
        min: Option<Rational>,
        max: Option<Rational>,
    },
    Text,
    Boolean,
}

impl ParamType {
    /// ¿Es `value` de este tipo y está dentro de los límites?
    #[must_use]
    pub fn admits(&self, value: &ParamValue) -> bool {
        match (self, value) {
            (Self::Integer { min, max }, ParamValue::Integer(n)) => {
                min.is_none_or(|m| *n >= m) && max.is_none_or(|m| *n <= m)
            }
            // Un entero también es un número válido.
            (Self::Number { min, max }, ParamValue::Integer(_) | ParamValue::Number(_)) => {
                let Some(v) = value.as_number() else {
                    return false;
                };
                min.is_none_or(|m| v.numeric_cmp(m) != Ordering::Less)
                    && max.is_none_or(|m| v.numeric_cmp(m) != Ordering::Greater)
            }
            (Self::Text, ParamValue::Text(_)) | (Self::Boolean, ParamValue::Boolean(_)) => true,
            _ => false,
        }
    }
}

/// De dónde sale el valor al invocar.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum Exposure {
    /// De la petición: `slot` es el nombre del dato que hay que extraer de ella (p. ej. `"increase_pct"`).
    Request { slot: String },
    /// Fijo: se usa siempre el valor observado. Se documenta por qué no se parametriza.
    Fixed { reason: String },
}

/// Cómo se obtiene el literal del código a partir del valor del parámetro.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum Transform {
    /// El literal es el valor.
    Identity,
    /// `literal = scale · valor + offset`. Ejemplo: un porcentaje `p` escrito como factor `1 + p/100` es
    /// `scale = 1/100`, `offset = 1`.
    Affine { scale: Rational, offset: Rational },
}

impl Transform {
    /// El literal que corresponde a `value`, o `None` si no se puede calcular (tipo no numérico, desbordamiento).
    #[must_use]
    pub fn apply(&self, value: &ParamValue) -> Option<ParamValue> {
        match self {
            Self::Identity => Some(value.clone()),
            Self::Affine { scale, offset } => value
                .as_number()?
                .checked_mul(*scale)?
                .checked_add(*offset)
                .map(ParamValue::Number),
        }
    }
}

/// ¿Es esta aparición el parámetro?
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum BindingStatus {
    /// Podría serlo, pero la evidencia no basta: **se conserva el literal**.
    Candidate,
    /// Lo es, con evidencia suficiente: se sustituye por el valor de la invocación.
    Bound,
    /// Se examinó y no lo es (p. ej. el mismo número con otro significado).
    Rejected,
}

/// Evidencia que relaciona un parámetro con una aparición concreta.
///
/// La igualdad entre el valor observado (transformado) y el literal **no** se guarda: es una condición
/// necesaria que [`SkillProgram::validate`](super::SkillProgram::validate) recalcula, y nunca basta por sí sola.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum Evidence {
    /// La petición menciona el valor en este fragmento (p. ej. `"increased by 20%"`).
    RequestMention { excerpt: String },
    /// El literal se asigna a un identificador cuyo nombre corresponde al dato (p. ej. `FROM_BUS = 64`).
    IdentifierName { identifier: String },
    /// El literal llega a una operación que lo usa en el papel del dato (flujo de datos en el código).
    DataFlow { description: String },
    /// La misma vinculación aparece en `agreeing` de los `total` programas comparables. El consenso es
    /// evidencia débil: no demuestra que la vinculación sea correcta.
    CrossTrace { agreeing: u32, total: u32 },
    /// Comprobación propia del compilador: cambiar el valor cambia la salida como se espera.
    DifferentialCheck { description: String },
    /// Afirmación de una persona, registrada como intervención manual.
    Manual { note: String },
}

/// Qué regla tomó la decisión, y de qué tipo es (instrucción 9 del protocolo: registrar las intervenciones
/// manuales y distinguir las reglas genéricas de las heurísticas adaptadas a la tarea).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Decision {
    /// Identificador de la regla (p. ej. `"bind.identifier_and_request_mention"`).
    pub rule: String,
    pub kind: RuleKind,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RuleKind {
    /// Válida para cualquier habilidad.
    Generic,
    /// Escrita o ajustada para esta tarea.
    TaskHeuristic,
    /// Una persona decidió.
    Manual,
}

/// Una aparición de un literal en un artefacto.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Occurrence {
    pub artifact: ArtifactId,
    /// Rango de bytes del literal en el contenido del artefacto.
    pub span: SourceSpan,
    /// El literal tal como está escrito (p. ej. `"1.2"`).
    pub text: String,
    /// Su valor.
    pub literal: ParamValue,
    pub transform: Transform,
    pub status: BindingStatus,
    pub evidence: Vec<Evidence>,
    pub decision: Decision,
}

/// Un parámetro de la habilidad.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Parameter {
    pub name: ParameterName,
    pub ty: ParamType,
    /// Valor en la ejecución de la que se compiló.
    pub observed: ParamValue,
    pub exposure: Exposure,
    pub occurrences: Vec<Occurrence>,
}
