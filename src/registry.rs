//! Capability Registry (C2.02.02): catálogo tipado de unidades de ejecución y ejecutores candidatos.
//!
//! Independiente de la tarea, del agente y del proveedor. Separa perfiles sintéticos de perfiles
//! medidos y conserva procedencia, versión, dominio de validez, incertidumbre y garantías de efectos.

pub mod error;
pub mod profile;
pub mod types;

use std::collections::{BTreeMap, BTreeSet};

use serde::{Deserialize, Serialize};

pub use error::RegistryError;
pub use profile::{CostModel, Executor, ExecutorProfile, ReliabilityEvidence, SampleEstimate};
pub use types::{
    Effect, EffectEnforcement, EffectScope, ExecutionContract, ExecutionUnit, ExecutorClass,
    ExecutorId, ProfileOrigin, UnitId,
};

/// Catálogo tipado de unidades de ejecución y ejecutores candidatos.
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct CapabilityRegistry {
    units: BTreeMap<UnitId, ExecutionUnit>,
    executors: BTreeMap<ExecutorId, Executor>,
}

impl CapabilityRegistry {
    /// Crea un registro vacío.
    #[must_use]
    pub fn new() -> Self {
        Self::default()
    }

    /// Registra una unidad de ejecución validando su contrato.
    ///
    /// # Errors
    /// Devuelve error si ya existe la unidad o si su contrato contiene valores inválidos.
    pub fn register_unit(&mut self, unit: ExecutionUnit) -> Result<(), RegistryError> {
        if self.units.contains_key(&unit.id) {
            return Err(RegistryError::DuplicateUnit(unit.id));
        }
        unit.contract
            .validate(&format!("unit({})", unit.id.as_str()))?;
        for (idx, dep) in unit.info_dependencies.iter().enumerate() {
            dep.validate(&format!(
                "unit({}).info_dependencies[{idx}]",
                unit.id.as_str()
            ))?;
        }
        self.units.insert(unit.id.clone(), unit);
        Ok(())
    }

    /// Registra un ejecutor candidato para una unidad ya existente.
    ///
    /// # Errors
    /// Devuelve error si el ejecutor está duplicado, su unidad no existe o su perfil es inválido.
    pub fn register_executor(&mut self, executor: Executor) -> Result<(), RegistryError> {
        if self.executors.contains_key(&executor.id) {
            return Err(RegistryError::DuplicateExecutor(executor.id));
        }
        if !self.units.contains_key(&executor.unit_id) {
            return Err(RegistryError::UnknownUnit(executor.unit_id));
        }
        executor
            .profile
            .validate(&format!("executor({})", executor.id.as_str()))?;
        if let Some(plan) = &executor.context_plan {
            plan.validate(&format!("executor({}).context_plan", executor.id.as_str()))?;
        }
        self.executors.insert(executor.id.clone(), executor);
        Ok(())
    }

    /// Obtiene una unidad por su identificador.
    #[must_use]
    pub fn unit(&self, id: &UnitId) -> Option<&ExecutionUnit> {
        self.units.get(id)
    }

    /// Devuelve todas las unidades registradas en orden estable.
    #[must_use]
    pub fn units(&self) -> &BTreeMap<UnitId, ExecutionUnit> {
        &self.units
    }

    /// Obtiene un ejecutor por su identificador.
    #[must_use]
    pub fn executor(&self, id: &ExecutorId) -> Option<&Executor> {
        self.executors.get(id)
    }

    /// Devuelve todos los ejecutores candidatos registrados para `unit_id`.
    #[must_use]
    pub fn executors_for(&self, unit_id: &UnitId) -> Vec<&Executor> {
        self.executors
            .values()
            .filter(|e| &e.unit_id == unit_id)
            .collect()
    }

    /// Valida el registro completo (referencias, perfiles, contratos y aciclicidad del DAG)
    /// y devuelve un orden topológico determinista de las unidades.
    ///
    /// # Errors
    /// Devuelve [`RegistryError`] si falta alguna dependencia, hay ciclos o algún campo es inválido.
    pub fn topological_order(&self) -> Result<Vec<UnitId>, RegistryError> {
        for unit in self.units.values() {
            unit.contract
                .validate(&format!("unit({})", unit.id.as_str()))?;
            for (idx, dep) in unit.info_dependencies.iter().enumerate() {
                dep.validate(&format!(
                    "unit({}).info_dependencies[{idx}]",
                    unit.id.as_str()
                ))?;
            }
            for dep in &unit.depends_on {
                if !self.units.contains_key(dep) {
                    return Err(RegistryError::UnknownUnit(dep.clone()));
                }
            }
        }
        for exec in self.executors.values() {
            if !self.units.contains_key(&exec.unit_id) {
                return Err(RegistryError::UnknownUnit(exec.unit_id.clone()));
            }
            exec.profile
                .validate(&format!("executor({})", exec.id.as_str()))?;
            for (field, ev) in [
                ("quality", &exec.profile.quality),
                ("coverage", &exec.profile.coverage),
            ] {
                if let ReliabilityEvidence::PipelineJoint { absorbed_by, .. } = ev {
                    if !self.units.contains_key(absorbed_by) {
                        return Err(RegistryError::UnknownUnit(absorbed_by.clone()));
                    }
                    if absorbed_by == &exec.unit_id {
                        return Err(RegistryError::InvalidValue {
                            context: format!("executor({}).profile.{field}", exec.id.as_str()),
                            reason:
                                "PipelineJoint.absorbed_by no puede referenciar a la propia unidad"
                                    .to_string(),
                        });
                    }
                }
            }
            if let Some(plan) = &exec.context_plan {
                plan.validate(&format!("executor({}).context_plan", exec.id.as_str()))?;
            }
        }

        // Algoritmo de Kahn con BTreeSet para orden determinista.
        let mut indegree: BTreeMap<UnitId, usize> = BTreeMap::new();
        let mut dependents: BTreeMap<UnitId, Vec<UnitId>> = BTreeMap::new();
        for unit in self.units.values() {
            indegree.insert(unit.id.clone(), unit.depends_on.len());
            for dep in &unit.depends_on {
                dependents
                    .entry(dep.clone())
                    .or_default()
                    .push(unit.id.clone());
            }
        }

        let mut ready: BTreeSet<UnitId> = indegree
            .iter()
            .filter(|&(_, &deg)| deg == 0)
            .map(|(id, _)| id.clone())
            .collect();

        let mut order = Vec::with_capacity(self.units.len());
        while let Some(id) = ready.pop_first() {
            order.push(id.clone());
            if let Some(children) = dependents.get(&id) {
                for child in children {
                    if let Some(deg) = indegree.get_mut(child) {
                        *deg -= 1;
                        if *deg == 0 {
                            ready.insert(child.clone());
                        }
                    }
                }
            }
        }

        if order.len() != self.units.len() {
            if let Some((cyclic, _)) = indegree.into_iter().find(|&(_, deg)| deg > 0) {
                return Err(RegistryError::CyclicDependency(cyclic));
            }
        }

        Ok(order)
    }
}
