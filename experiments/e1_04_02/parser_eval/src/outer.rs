//! Capa externa de los comandos de Codex en Windows.
//!
//! Hipótesis (a verificar): Codex muestra el comando uniendo el argv con el citado POSIX del crate `shlex`.
//! Si es así, `split` recupera el argv y `try_join(argv)` reproduce el texto original **byte a byte**.
//! La ida y vuelta exacta es la prueba de corrección: no basta con que `split` no falle.

use serde_json::{Value, json};

pub fn analyze(text: &str) -> Value {
    let v2 = shlex::split(text);
    let v1 = shlex1::split(text);
    let roundtrip_v2 = v2
        .as_ref()
        .and_then(|a| shlex::try_join(a.iter().map(String::as_str)).ok());
    let roundtrip_v1 = v1
        .as_ref()
        .and_then(|a| shlex1::try_join(a.iter().map(String::as_str)).ok());
    json!({
        "argv": v2,
        "split_ok": v2.is_some(),
        "split_agree_v1_v2": v1 == v2,
        "roundtrip_exact_shlex2": roundtrip_v2.as_deref() == Some(text),
        "roundtrip_exact_shlex1": roundtrip_v1.as_deref() == Some(text),
    })
}
