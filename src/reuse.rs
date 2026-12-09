//! Context Compiler y Reuse Engine genéricos (C3.01.2): dependencias de información,
//! planes de contexto, contrato de validez exacta, protección TOCTOU e invalidación conservadora.
//!
//! Módulo 100 % independiente del dominio. No implementa caché semántica ni bases vectoriales.

pub mod contract;
pub mod store;
pub mod types;

#[cfg(test)]
mod tests;

pub use contract::{
    NetworkReusePolicy, ReuseRejection, SnapshotToken, ValidityContract, ValidityKeyInput,
    can_safely_reuse, canonical_validity_key,
};
pub use store::{
    CacheEntry, ChangeEvent, ContractVerificationReceipt, ContractVerifierFn, ExactCacheStore,
    InsertRejection, LookupResult, MissReason, RestoreReport, RevDepNode, RuntimeVerifierRegistry,
    VerifiedInsertRequest,
};
pub use types::{
    ContextClass, ContextPlan, DependencyCompleteness, DependencyEvidence, DependencyKind,
    DependencyTarget, InformationDependency, Observability, RedundancyEvidence,
};
