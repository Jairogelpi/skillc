//! Almacén de caché exacta con índice de dependencias inversas e invalidación conservadora (C3.01.2).

use std::collections::{BTreeMap, BTreeSet, VecDeque};

use serde::{Deserialize, Serialize};

use crate::manifest::ExecutionMode;
use crate::registry::{ExecutionUnit, UnitId};

use super::contract::{
    ReuseRejection, SnapshotToken, ValidityContract, ValidityKeyInput, can_safely_reuse,
    canonical_validity_key,
};
use super::types::{ContextClass, DependencyTarget};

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
    /// Resumen SHA-256 del `payload` en el momento de verificación contractual (C4.01-R1 F).
    #[serde(default)]
    pub payload_sha256: String,
    /// Verificador autorizado del runtime que emitió el testigo contractual (C4.01-R1 F).
    #[serde(default)]
    pub verifier_id: String,
    /// Procedencia original de ejecución (`Real`, `Simulated`, `Replayed`, `Unconfigured`; C4.03).
    #[serde(default)]
    pub source_mode: ExecutionMode,
    /// Instantánea de huellas en el momento de creación.
    pub snapshot: SnapshotToken,
    /// Instante de creación (segundos Unix).
    pub created_at_epoch_secs: u64,
    /// Vigencia máxima opcional (segundos).
    pub max_age_secs: Option<u64>,
    /// Dependencias registradas para invalidación inversa.
    pub tracked_targets: Vec<DependencyTarget>,
}

/// Informe de saneamiento al restaurar un [`ExactCacheStore`] desde persistencia (C4.01-R1 F).
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct RestoreReport {
    /// Entradas válidas conservadas tras verificar integridad y verificador vigente.
    pub retained_entries: usize,
    /// Entradas descartadas por payload manipulado, verificador revocado o instantánea vacía.
    pub dropped_entries: usize,
    /// Nodos del índice inverso reconstruidos desde las entradas válidas.
    pub rebuilt_rev_dep_nodes: usize,
}

/// Motivo de fallo o rechazo en consulta de caché.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum MissReason {
    /// La clave no existe o fue invalidada.
    NotFound,
    /// La entrada superó su `max_age_secs`.
    Expired,
    /// El reloj retrocedió (`now < created_at`): tratamiento conservador *fail-closed*.
    ClockSkew,
    /// Falta una huella crítica en el estado actual (tratamiento *fail-closed*).
    MissingStateDigest(String),
    /// Una huella del estado actual difiere de la instantánea de la entrada.
    StateDigestMismatch {
        /// Dependencia con discrepancia.
        dep_id: String,
    },
    /// El `payload` almacenado no coincide con su `payload_sha256` verificado (*fail-closed*).
    IntegrityViolation(String),
    /// El verificador que avaló la entrada ya no está autorizado por la política vigente.
    VerifierRevoked(String),
}

/// Función pura de verificación contractual registrada en el runtime.
pub type ContractVerifierFn = fn(&str) -> Result<(), String>;

/// Registro de verificadores autorizados por el runtime (C3.03).
///
/// Impide que un llamador fabrique un [`ContractVerificationReceipt`] mediante una clausura
/// trivial (`|_| Ok(())`) sin pasar por un verificador registrado por el runtime.
/// Nota: certifica comprobación contractual/estructural en ejecución, no equivalencia semántica
/// frente a respuestas reservadas de evaluación.
#[derive(Debug, Default)]
pub struct RuntimeVerifierRegistry {
    verifiers: BTreeMap<String, ContractVerifierFn>,
}

impl RuntimeVerifierRegistry {
    /// Crea un registro vacío de verificadores autorizados.
    #[must_use]
    pub fn new() -> Self {
        Self::default()
    }

    /// Registra un verificador autorizado bajo `verifier_id`.
    ///
    /// # Errors
    /// Devuelve error si `verifier_id` está vacío o ya existe.
    pub fn register(
        &mut self,
        verifier_id: impl Into<String>,
        check: ContractVerifierFn,
    ) -> Result<(), String> {
        let vid = verifier_id.into();
        if vid.trim().is_empty() {
            return Err("verifier_id no puede estar vacío".to_string());
        }
        if self.verifiers.contains_key(&vid) {
            return Err(format!("verificador duplicado: {vid}"));
        }
        self.verifiers.insert(vid, check);
        Ok(())
    }

    /// Ejecuta un verificador autorizado y emite un [`ContractVerificationReceipt`] ligado al `payload`.
    ///
    /// # Errors
    /// Devuelve error si el verificador no está registrado o si la comprobación falla.
    pub fn verify(
        &self,
        verifier_id: &str,
        payload: &str,
    ) -> Result<ContractVerificationReceipt, String> {
        let check = self
            .verifiers
            .get(verifier_id)
            .ok_or_else(|| format!("verificador no autorizado por el runtime: {verifier_id}"))?;
        check(payload)?;
        Ok(ContractVerificationReceipt {
            verifier_id: verifier_id.to_string(),
            payload_sha256: crate::compiler::sha256::hex(payload.as_bytes()),
        })
    }
}

/// Testigo tipado que certifica que un resultado ha superado un verificador autorizado por el runtime.
///
/// Nota: certifica comprobación estructural/contractual en runtime, nunca corrección semántica
/// frente a etiquetas reservadas del benchmark.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ContractVerificationReceipt {
    verifier_id: String,
    payload_sha256: String,
}

impl ContractVerificationReceipt {
    /// Identificador del verificador que emitió el testigo.
    #[must_use]
    pub fn verifier_id(&self) -> &str {
        &self.verifier_id
    }
}

/// Motivo de rechazo al intentar incorporar una entrada al almacén de producción.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum InsertRejection {
    /// La unidad o el contrato no admiten reutilización segura.
    ContractViolation(Vec<ReuseRejection>),
    /// El testigo de verificación no corresponde al `payload` suministrado.
    UnverifiedResult,
    /// El verificador que emitió el testigo no está autorizado por este almacén/runtime.
    UnauthorizedVerifier(String),
    /// Los permisos de `key_input` no coinciden con el ámbito autorizado.
    PermissionScopeMismatch,
    /// Faltan huellas obligatorias en la instantánea (`SnapshotToken` incompleto o vacío).
    IncompleteSnapshot {
        /// Dependencia o clave faltante en `snapshot.state_digests`.
        missing_dep: String,
    },
    /// Una dependencia rastreada es `Opaque`.
    OpaqueTarget,
    /// `key_input.unit_id` no coincide con `unit.id`.
    UnitMismatch,
}

/// Petición verificada para almacenar una entrada en [`ExactCacheStore`].
#[derive(Debug, Clone)]
pub struct VerifiedInsertRequest<'a> {
    /// Unidad de ejecución propietaria.
    pub unit: &'a ExecutionUnit,
    /// Contrato de validez completo.
    pub contract: &'a ValidityContract,
    /// Entrada canónica de siete dimensiones (la clave SHA-256 se calcula internamente).
    pub key_input: &'a ValidityKeyInput,
    /// Permisos autorizados esperados (`key_input.permissions` debe coincidir exactamente).
    pub authorized_permissions: &'a BTreeMap<String, String>,
    /// Testigo emitido por un verificador contractual efectivo sobre `payload`.
    pub verification_receipt: ContractVerificationReceipt,
    /// Resultado serializado verificado.
    pub payload: String,
    /// Procedencia original del resultado (`Real`, `Simulated`, `Replayed`, `Unconfigured`).
    pub source_mode: ExecutionMode,
    /// Instantánea completa de huellas de todas las dependencias obligatorias.
    pub snapshot: SnapshotToken,
    /// Instante de creación (segundos Unix).
    pub created_at_epoch_secs: u64,
    /// Objetivos de dependencia para indexación inversa.
    pub tracked_targets: Vec<DependencyTarget>,
}

/// Resultado de consultar y verificar una entrada en [`ExactCacheStore`].
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum LookupResult {
    /// Acierto válido verificado frente al estado actual.
    Hit {
        /// Resultado almacenado.
        payload: String,
        /// Procedencia original de ejecución del resultado almacenado (C4.03).
        source_mode: ExecutionMode,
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

/// Almacén en memoria de caché exacta con índice inverso, invalidación transitiva y guarda TOCTOU.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct ExactCacheStore {
    entries: BTreeMap<String, CacheEntry>,
    #[serde(with = "rev_deps_serde")]
    rev_deps: BTreeMap<RevDepNode, BTreeSet<String>>,
    /// Mapa de propagación aguas abajo (`upstream -> {downstreams}`) para invalidación transitiva.
    #[serde(default)]
    downstream_units: BTreeMap<UnitId, BTreeSet<UnitId>>,
    /// Verificadores autorizados por el runtime para aceptar entradas en caché.
    #[serde(default)]
    authorized_verifiers: BTreeSet<String>,
    metrics: StoreMetrics,
}

mod rev_deps_serde {
    use super::{BTreeMap, BTreeSet, RevDepNode};
    use serde::{Deserialize, Deserializer, Serialize, Serializer};

    pub fn serialize<S>(
        map: &BTreeMap<RevDepNode, BTreeSet<String>>,
        serializer: S,
    ) -> Result<S::Ok, S::Error>
    where
        S: Serializer,
    {
        let vec: Vec<(&RevDepNode, &BTreeSet<String>)> = map.iter().collect();
        vec.serialize(serializer)
    }

    pub fn deserialize<'de, D>(
        deserializer: D,
    ) -> Result<BTreeMap<RevDepNode, BTreeSet<String>>, D::Error>
    where
        D: Deserializer<'de>,
    {
        let vec = Vec::<(RevDepNode, BTreeSet<String>)>::deserialize(deserializer)?;
        Ok(vec.into_iter().collect())
    }
}

impl ExactCacheStore {
    /// Crea un almacén vacío.
    #[must_use]
    pub fn new() -> Self {
        Self::default()
    }

    /// Autoriza un identificador de verificador del runtime en este almacén.
    pub fn authorize_verifier(&mut self, verifier_id: impl Into<String>) {
        self.authorized_verifiers.insert(verifier_id.into());
    }

    /// Registra las dependencias aguas arriba de una unidad para habilitar invalidación transitiva.
    pub fn register_unit_dag(&mut self, unit: &ExecutionUnit) {
        for upstream in &unit.depends_on {
            self.downstream_units
                .entry(upstream.clone())
                .or_default()
                .insert(unit.id.clone());
        }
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

    /// Verifica el contrato completo, calcula la clave canónica e inserta la entrada en el almacén.
    ///
    /// Corrección C3.01 §3.1: nunca admite entradas sin verificar, instantáneas incompletas o
    /// permisos distintos del ámbito autorizado.
    ///
    /// # Errors
    /// Devuelve [`InsertRejection`] si falla cualquier comprobación del contrato o la instantánea.
    pub fn insert_verified(
        &mut self,
        req: VerifiedInsertRequest<'_>,
    ) -> Result<String, InsertRejection> {
        if !self
            .authorized_verifiers
            .contains(req.verification_receipt.verifier_id())
        {
            return Err(InsertRejection::UnauthorizedVerifier(
                req.verification_receipt.verifier_id().to_string(),
            ));
        }
        let actual_digest = crate::compiler::sha256::hex(req.payload.as_bytes());
        if req.verification_receipt.payload_sha256 != actual_digest {
            return Err(InsertRejection::UnverifiedResult);
        }
        if req.key_input.unit_id != req.unit.id {
            return Err(InsertRejection::UnitMismatch);
        }
        if &req.key_input.permissions != req.authorized_permissions {
            return Err(InsertRejection::PermissionScopeMismatch);
        }
        if let Err(errs) = can_safely_reuse(req.unit, req.contract) {
            return Err(InsertRejection::ContractViolation(errs));
        }
        for dep in &req.unit.info_dependencies {
            if dep.class == ContextClass::Mandatory
                && !req.snapshot.state_digests.contains_key(&dep.dep_id)
            {
                return Err(InsertRejection::IncompleteSnapshot {
                    missing_dep: dep.dep_id.clone(),
                });
            }
        }
        for key_dep in &req.contract.key_deps {
            if !req.snapshot.state_digests.contains_key(key_dep) {
                return Err(InsertRejection::IncompleteSnapshot {
                    missing_dep: key_dep.clone(),
                });
            }
        }
        if req
            .tracked_targets
            .iter()
            .any(|t| matches!(t, DependencyTarget::Opaque))
        {
            return Err(InsertRejection::OpaqueTarget);
        }

        self.register_unit_dag(req.unit);
        let key = canonical_validity_key(req.key_input);
        let entry = CacheEntry {
            key: key.clone(),
            unit_id: req.unit.id.clone(),
            payload: req.payload,
            payload_sha256: actual_digest,
            verifier_id: req.verification_receipt.verifier_id().to_string(),
            source_mode: req.source_mode,
            snapshot: req.snapshot,
            created_at_epoch_secs: req.created_at_epoch_secs,
            max_age_secs: req.contract.max_age_secs,
            tracked_targets: req.tracked_targets,
        };
        self.insert_internal(entry);
        Ok(key)
    }

    fn insert_internal(&mut self, entry: CacheEntry) {
        let key = entry.key.clone();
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
    }

    /// Sanea el almacén tras restaurarlo desde disco (C4.01-R1 F):
    /// - sustituye `authorized_verifiers` por los de la política vigente (nunca confía en disco);
    /// - descarta entradas cuyo `payload_sha256` no coincida, cuyo verificador esté revocado o
    ///   cuya instantánea esté vacía;
    /// - reconstruye por completo `rev_deps` desde las entradas válidas restantes.
    pub fn sanitize_after_restore(
        &mut self,
        policy_authorized_verifiers: &BTreeSet<String>,
    ) -> RestoreReport {
        self.authorized_verifiers
            .clone_from(policy_authorized_verifiers);
        let old_entries = std::mem::take(&mut self.entries);
        self.rev_deps.clear();

        let mut retained_entries = 0usize;
        let mut dropped_entries = 0usize;

        for (key, entry) in old_entries {
            let verifier_ok = !entry.verifier_id.is_empty()
                && self.authorized_verifiers.contains(&entry.verifier_id);
            let digest_ok = !entry.payload_sha256.is_empty()
                && crate::compiler::sha256::hex(entry.payload.as_bytes()) == entry.payload_sha256;
            let snapshot_ok = !entry.snapshot.state_digests.is_empty();
            let key_ok = entry.key == key;

            if verifier_ok && digest_ok && snapshot_ok && key_ok {
                self.insert_internal(entry);
                retained_entries += 1;
            } else {
                dropped_entries += 1;
            }
        }

        RestoreReport {
            retained_entries,
            dropped_entries,
            rebuilt_rev_dep_nodes: self.rev_deps.len(),
        }
    }

    /// Consulta y verifica una entrada frente al estado externo actual y la vigencia temporal.
    ///
    /// Política *fail-closed*: ante reloj inconsistente (`now < created_at`), expiración, huella
    /// ausente, discrepancia, payload manipulado o verificador revocado, elimina la entrada y
    /// devuelve [`LookupResult::Miss`].
    pub fn lookup_and_verify(
        &mut self,
        key: &str,
        current_state: &BTreeMap<String, String>,
        now_epoch_secs: u64,
    ) -> LookupResult {
        self.metrics.lookups += 1;

        let check = if let Some(entry) = self.entries.get(key) {
            if entry.verifier_id.is_empty()
                || !self.authorized_verifiers.contains(&entry.verifier_id)
            {
                Err(MissReason::VerifierRevoked(entry.verifier_id.clone()))
            } else if entry.payload_sha256.is_empty()
                || crate::compiler::sha256::hex(entry.payload.as_bytes()) != entry.payload_sha256
            {
                Err(MissReason::IntegrityViolation(key.to_string()))
            } else if now_epoch_secs < entry.created_at_epoch_secs {
                Err(MissReason::ClockSkew)
            } else if let Some(max_age) = entry.max_age_secs {
                if now_epoch_secs - entry.created_at_epoch_secs > max_age {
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
                    source_mode: entry.source_mode,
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

    /// Aplica un evento de cambio e invalida conservadoramente las entradas afectadas y
    /// todas las unidades dependientes aguas abajo en el DAG (invalidación transitiva).
    ///
    /// Devuelve el número total de entradas eliminadas.
    pub fn apply_change(&mut self, event: &ChangeEvent) -> usize {
        let mut keys_to_remove = self.affected_keys(event);
        // Propagación transitiva: cualquier unidad con entradas invalidadas invalida a sus descendientes.
        let mut queue: VecDeque<UnitId> = keys_to_remove
            .iter()
            .filter_map(|k| self.entries.get(k).map(|e| e.unit_id.clone()))
            .collect();
        if let ChangeEvent::VersionChanged { unit_id } = event {
            queue.push_back(unit_id.clone());
        } else if let ChangeEvent::PolicyOrConfigChanged { unit_id: Some(uid) } = event {
            queue.push_back(uid.clone());
        }

        let mut visited = BTreeSet::new();
        while let Some(uid) = queue.pop_front() {
            if !visited.insert(uid.clone()) {
                continue;
            }
            if let Some(children) = self.downstream_units.get(&uid) {
                for child in children {
                    self.collect_keys(
                        &RevDepNode::UnitAll {
                            unit_id: child.clone(),
                        },
                        &mut keys_to_remove,
                    );
                    queue.push_back(child.clone());
                }
            }
        }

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
