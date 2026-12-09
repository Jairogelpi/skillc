//! Almacén de caché exacta con índice de dependencias inversas e invalidación conservadora (C3.01.2).

use std::collections::{BTreeMap, BTreeSet};

use serde::{Deserialize, Serialize};

use crate::registry::UnitId;

use super::contract::SnapshotToken;
use super::types::DependencyTarget;

/// Nodo indexable en el grafo de dependencias inversas (`RevDep`).
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
pub enum RevDepNode {
    /// Campo concreto de un registro.
    ExactField {
        /// Fuente lógica.
        source: String,
        /// Clave del registro.
        key: String,
        /// Campo específico.
        field: String,
    },
    /// Registro individual.
    RecordKey {
        /// Fuente lógica.
        source: String,
        /// Clave del registro.
        key: String,
    },
    /// Búsqueda negativa: ausencia de `key` en `source`.
    NegativeLookup {
        /// Fuente lógica.
        source: String,
        /// Clave ausente.
        key: String,
    },
    /// Conjunto de registros que cumplen un predicado sobre `source`.
    ExistenceSet {
        /// Fuente lógica.
        source: String,
        /// Predicado canónico.
        predicate: String,
    },
    /// Fragmento de documento.
    DocumentSlice {
        /// Fuente o documento.
        source: String,
        /// Identificador de fragmento.
        slice_id: String,
    },
    /// Fuente completa (cualquier cambio estructural o de conjunto la invalida).
    WholeSource {
        /// Fuente lógica.
        source: String,
    },
    /// Toda la unidad (invalidación por versión, configuración, permisos o esquema).
    UnitAll {
        /// Identificador de unidad.
        unit_id: UnitId,
    },
    /// Índice global de todas las entradas por fuente (para cambios estructurales).
    SourceAny {
        /// Fuente lógica.
        source: String,
    },
}

/// Evento de cambio de estado sobre el que opera la invalidación conservadora.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub enum ChangeEvent {
    /// Se inserta un nuevo registro `key` en `source` (invalida `NegativeLookup` y `ExistenceSet`).
    RecordInserted {
        /// Fuente modificada.
        source: String,
        /// Clave insertada.
        key: String,
    },
    /// Se actualiza un registro existente (opcionalmente un único campo).
    RecordUpdated {
        /// Fuente modificada.
        source: String,
        /// Clave modificada.
        key: String,
        /// Campo concreto si se conoce con certeza; `None` si cambió el registro completo.
        field: Option<String>,
    },
    /// Se elimina un registro existente.
    RecordDeleted {
        /// Fuente modificada.
        source: String,
        /// Clave eliminada.
        key: String,
    },
    /// Cambia el esquema, estructura o totalidad de una fuente.
    SourceStructureChanged {
        /// Fuente modificada.
        source: String,
    },
    /// Cambia el código, prompt, modelo o `SKILL.md` de una unidad.
    VersionChanged {
        /// Unidad afectada.
        unit_id: UnitId,
    },
    /// Cambia la configuración o política de permisos de una unidad (o global si `None`).
    PolicyOrConfigChanged {
        /// Unidad afectada, o `None` para invalidar todo el almacén.
        unit_id: Option<UnitId>,
    },
}

/// Entrada almacenada en la caché exacta.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct CacheEntry {
    /// Clave SHA-256 canónica de 7 dimensiones.
    pub key: String,
    /// Unidad propietaria de la entrada.
    pub unit_id: UnitId,
    /// Resultado serializado verificado.
    pub payload: String,
    /// Instantánea de huellas en el momento de creación.
    pub snapshot: SnapshotToken,
    /// Instante de creación (segundos Unix).
    pub created_at_epoch_secs: u64,
    /// Vigencia máxima opcional (segundos).
    pub max_age_secs: Option<u64>,
    /// Dependencias registradas para invalidación inversa.
    pub tracked_targets: Vec<DependencyTarget>,
}

/// Motivo de fallo o rechazo en consulta de caché.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum MissReason {
    /// La clave no existe o fue invalidada.
    NotFound,
    /// La entrada superó su `max_age_secs`.
    Expired,
    /// Falta una huella crítica en el estado actual (tratamiento *fail-closed*).
    MissingStateDigest(String),
    /// Una huella del estado actual difiere de la instantánea de la entrada.
    StateDigestMismatch {
        /// Dependencia con discrepancia.
        dep_id: String,
    },
}

/// Resultado de consultar y verificar una entrada en [`ExactCacheStore`].
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum LookupResult {
    /// Acierto válido verificado frente al estado actual.
    Hit {
        /// Resultado almacenado.
        payload: String,
        /// Instantánea asociada para recomprobación TOCTOU antes de aplicar efectos.
        snapshot: SnapshotToken,
    },
    /// Fallo de caché (incluye invalidaciones *fail-closed*).
    Miss(MissReason),
}

/// Métricas acumuladas del almacén sobre secuencias de peticiones.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct StoreMetrics {
    /// Número total de consultas.
    pub lookups: u64,
    /// Aciertos válidos devueltos.
    pub hits: u64,
    /// Fallos (incluyendo expirados o discrepancias de estado).
    pub misses: u64,
    /// Entradas eliminadas por eventos de invalidación.
    pub invalidations: u64,
    /// Rechazos en recomprobación TOCTOU previa a aplicar efectos.
    pub toctou_abstentions: u64,
}

/// Almacén en memoria de caché exacta con índice inverso y protección TOCTOU.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct ExactCacheStore {
    entries: BTreeMap<String, CacheEntry>,
    rev_deps: BTreeMap<RevDepNode, BTreeSet<String>>,
    metrics: StoreMetrics,
}

impl ExactCacheStore {
    /// Crea un almacén vacío.
    #[must_use]
    pub fn new() -> Self {
        Self::default()
    }

    /// Devuelve las métricas acumuladas.
    #[must_use]
    pub const fn metrics(&self) -> StoreMetrics {
        self.metrics
    }

    /// Número de entradas activas actualmente en el almacén.
    #[must_use]
    pub fn len(&self) -> usize {
        self.entries.len()
    }

    /// Indica si el almacén está vacío.
    #[must_use]
    pub fn is_empty(&self) -> bool {
        self.entries.is_empty()
    }

    /// Inserta una entrada validada y registra todas sus dependencias en el índice inverso.
    ///
    /// Si algún objetivo es [`DependencyTarget::Opaque`], rechaza almacenar la entrada
    /// conservadoramente devolviendo `false`.
    pub fn insert(&mut self, entry: CacheEntry) -> bool {
        if entry
            .tracked_targets
            .iter()
            .any(|t| matches!(t, DependencyTarget::Opaque))
        {
            return false;
        }

        let key = entry.key.clone();
        // Limpiar posible entrada previa con la misma clave antes de reindexar.
        self.remove_entry(&key);

        let mut nodes = vec![RevDepNode::UnitAll {
            unit_id: entry.unit_id.clone(),
        }];
        for target in &entry.tracked_targets {
            match target {
                DependencyTarget::ExactField {
                    source,
                    key: rk,
                    field,
                } => {
                    nodes.push(RevDepNode::ExactField {
                        source: source.clone(),
                        key: rk.clone(),
                        field: field.clone(),
                    });
                    nodes.push(RevDepNode::SourceAny {
                        source: source.clone(),
                    });
                }
                DependencyTarget::RecordKey { source, key: rk } => {
                    nodes.push(RevDepNode::RecordKey {
                        source: source.clone(),
                        key: rk.clone(),
                    });
                    nodes.push(RevDepNode::SourceAny {
                        source: source.clone(),
                    });
                }
                DependencyTarget::NegativeLookup { source, key: rk } => {
                    nodes.push(RevDepNode::NegativeLookup {
                        source: source.clone(),
                        key: rk.clone(),
                    });
                    nodes.push(RevDepNode::SourceAny {
                        source: source.clone(),
                    });
                }
                DependencyTarget::ExistenceSet { source, predicate } => {
                    nodes.push(RevDepNode::ExistenceSet {
                        source: source.clone(),
                        predicate: predicate.clone(),
                    });
                    nodes.push(RevDepNode::SourceAny {
                        source: source.clone(),
                    });
                }
                DependencyTarget::DocumentSlice { source, slice_id } => {
                    nodes.push(RevDepNode::DocumentSlice {
                        source: source.clone(),
                        slice_id: slice_id.clone(),
                    });
                    nodes.push(RevDepNode::SourceAny {
                        source: source.clone(),
                    });
                }
                DependencyTarget::WholeSource { source } => {
                    nodes.push(RevDepNode::WholeSource {
                        source: source.clone(),
                    });
                    nodes.push(RevDepNode::SourceAny {
                        source: source.clone(),
                    });
                }
                DependencyTarget::Opaque => {}
            }
        }

        for node in nodes {
            self.rev_deps.entry(node).or_default().insert(key.clone());
        }
        self.entries.insert(key, entry);
        true
    }

    /// Consulta y verifica una entrada frente al estado externo actual y la vigencia temporal.
    ///
    /// Política *fail-closed*: ante expiración, huella ausente o discrepancia, elimina la entrada
    /// y devuelve [`LookupResult::Miss`].
    pub fn lookup_and_verify(
        &mut self,
        key: &str,
        current_state: &BTreeMap<String, String>,
        now_epoch_secs: u64,
    ) -> LookupResult {
        self.metrics.lookups += 1;

        let check = if let Some(entry) = self.entries.get(key) {
            if let Some(max_age) = entry.max_age_secs {
                if now_epoch_secs.saturating_sub(entry.created_at_epoch_secs) > max_age {
                    Err(MissReason::Expired)
                } else {
                    verify_snapshot(&entry.snapshot, current_state)
                }
            } else {
                verify_snapshot(&entry.snapshot, current_state)
            }
        } else {
            self.metrics.misses += 1;
            return LookupResult::Miss(MissReason::NotFound);
        };

        match check {
            Ok(()) => {
                self.metrics.hits += 1;
                let entry = &self.entries[key];
                LookupResult::Hit {
                    payload: entry.payload.clone(),
                    snapshot: entry.snapshot.clone(),
                }
            }
            Err(reason) => {
                self.remove_entry(key);
                self.metrics.misses += 1;
                self.metrics.invalidations += 1;
                LookupResult::Miss(reason)
            }
        }
    }

    /// Recomprobación TOCTOU previa a aplicar efectos (*Time of Use*).
    ///
    /// Si entre la consulta y el uso ha cambiado cualquier huella de la instantánea, rechaza el uso.
    ///
    /// # Errors
    /// Devuelve el motivo de abstención si el estado actual ya no coincide con la instantánea.
    pub fn reverify_before_commit(
        &mut self,
        snapshot: &SnapshotToken,
        current_state: &BTreeMap<String, String>,
    ) -> Result<(), MissReason> {
        match verify_snapshot(snapshot, current_state) {
            Ok(()) => Ok(()),
            Err(reason) => {
                self.metrics.toctou_abstentions += 1;
                Err(reason)
            }
        }
    }

    /// Aplica un evento de cambio e invalida conservadoramente todas las entradas afectadas.
    ///
    /// Devuelve el número de entradas eliminadas.
    pub fn apply_change(&mut self, event: &ChangeEvent) -> usize {
        let keys_to_remove = self.affected_keys(event);
        let count = keys_to_remove.len();
        for key in keys_to_remove {
            if self.remove_entry(&key) {
                self.metrics.invalidations += 1;
            }
        }
        count
    }

    fn affected_keys(&self, event: &ChangeEvent) -> BTreeSet<String> {
        let mut keys = BTreeSet::new();
        match event {
            ChangeEvent::RecordInserted { source, key } => {
                // Invalida búsquedas negativas de esa clave, WholeSource y cualquier ExistenceSet de la fuente.
                self.collect_keys(
                    &RevDepNode::NegativeLookup {
                        source: source.clone(),
                        key: key.clone(),
                    },
                    &mut keys,
                );
                self.collect_keys(
                    &RevDepNode::WholeSource {
                        source: source.clone(),
                    },
                    &mut keys,
                );
                self.collect_existence_sets(source, &mut keys);
            }
            ChangeEvent::RecordUpdated { source, key, field } => {
                if let Some(f) = field {
                    self.collect_keys(
                        &RevDepNode::ExactField {
                            source: source.clone(),
                            key: key.clone(),
                            field: f.clone(),
                        },
                        &mut keys,
                    );
                } else {
                    self.collect_exact_fields_for_record(source, key, &mut keys);
                }
                self.collect_keys(
                    &RevDepNode::RecordKey {
                        source: source.clone(),
                        key: key.clone(),
                    },
                    &mut keys,
                );
                self.collect_keys(
                    &RevDepNode::WholeSource {
                        source: source.clone(),
                    },
                    &mut keys,
                );
                self.collect_existence_sets(source, &mut keys);
            }
            ChangeEvent::RecordDeleted { source, key } => {
                self.collect_exact_fields_for_record(source, key, &mut keys);
                self.collect_keys(
                    &RevDepNode::RecordKey {
                        source: source.clone(),
                        key: key.clone(),
                    },
                    &mut keys,
                );
                self.collect_keys(
                    &RevDepNode::WholeSource {
                        source: source.clone(),
                    },
                    &mut keys,
                );
                self.collect_existence_sets(source, &mut keys);
            }
            ChangeEvent::SourceStructureChanged { source } => {
                self.collect_keys(
                    &RevDepNode::SourceAny {
                        source: source.clone(),
                    },
                    &mut keys,
                );
            }
            ChangeEvent::VersionChanged { unit_id } => {
                self.collect_keys(
                    &RevDepNode::UnitAll {
                        unit_id: unit_id.clone(),
                    },
                    &mut keys,
                );
            }
            ChangeEvent::PolicyOrConfigChanged { unit_id } => {
                if let Some(uid) = unit_id {
                    self.collect_keys(
                        &RevDepNode::UnitAll {
                            unit_id: uid.clone(),
                        },
                        &mut keys,
                    );
                } else {
                    keys.extend(self.entries.keys().cloned());
                }
            }
        }
        keys
    }

    fn collect_keys(&self, node: &RevDepNode, out: &mut BTreeSet<String>) {
        if let Some(set) = self.rev_deps.get(node) {
            out.extend(set.iter().cloned());
        }
    }

    fn collect_existence_sets(&self, source: &str, out: &mut BTreeSet<String>) {
        for (node, set) in &self.rev_deps {
            if let RevDepNode::ExistenceSet { source: s, .. } = node {
                if s == source {
                    out.extend(set.iter().cloned());
                }
            }
        }
    }

    fn collect_exact_fields_for_record(&self, source: &str, key: &str, out: &mut BTreeSet<String>) {
        for (node, set) in &self.rev_deps {
            if let RevDepNode::ExactField {
                source: s, key: rk, ..
            } = node
            {
                if s == source && rk == key {
                    out.extend(set.iter().cloned());
                }
            }
        }
    }

    fn remove_entry(&mut self, key: &str) -> bool {
        if self.entries.remove(key).is_none() {
            return false;
        }
        self.rev_deps.retain(|_, set| {
            set.remove(key);
            !set.is_empty()
        });
        true
    }
}

fn verify_snapshot(
    snapshot: &SnapshotToken,
    current_state: &BTreeMap<String, String>,
) -> Result<(), MissReason> {
    for (dep_id, expected_digest) in &snapshot.state_digests {
        let Some(actual) = current_state.get(dep_id) else {
            return Err(MissReason::MissingStateDigest(dep_id.clone()));
        };
        if actual != expected_digest {
            return Err(MissReason::StateDigestMismatch {
                dep_id: dep_id.clone(),
            });
        }
    }
    Ok(())
}
