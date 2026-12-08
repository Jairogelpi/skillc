//! Generador pseudoaleatorio determinista (`SplitMix64`), sin dependencias.
//!
//! Basta para elegir con semilla qué entradas se perturban: el resultado debe ser **reproducible** (misma semilla,
//! misma muestra en cualquier plataforma), no criptográfico.

#[derive(Debug, Clone)]
pub struct SplitMix64(u64);

impl SplitMix64 {
    #[must_use]
    pub fn new(seed: u64) -> Self {
        Self(seed)
    }

    pub fn next_u64(&mut self) -> u64 {
        // `wrapping_*`: el desbordamiento es parte del algoritmo, no un error (en modo depuración, `+` y `*`
        // normales provocarían un pánico).
        self.0 = self.0.wrapping_add(0x9E37_79B9_7F4A_7C15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        z ^ (z >> 31)
    }

    /// `k` índices distintos de `0..n`, en orden creciente (Fisher-Yates parcial). El sesgo del módulo es
    /// despreciable para `n` pequeños frente a 2⁶⁴.
    pub fn sample(&mut self, n: usize, k: usize) -> Vec<usize> {
        let mut idx: Vec<usize> = (0..n).collect();
        let k = k.min(n);
        for i in 0..k {
            let span = (n - i) as u64;
            let j = i + usize::try_from(self.next_u64() % span).unwrap_or(0);
            idx.swap(i, j);
        }
        let mut out = idx[..k].to_vec();
        out.sort_unstable();
        out
    }
}
