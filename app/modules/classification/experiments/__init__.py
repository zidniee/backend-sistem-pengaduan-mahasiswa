"""Offline dataset auditing, Linear SVM training experiments, and bundle export."""

from app.modules.classification.experiments.dataset import (
    AnonymizationResult,
    DatasetAuditReport,
    DatasetFormatError,
    DatasetRecord,
    PreparedSample,
    PreparedTargetDataset,
    anonymize_text,
    audit_dataset,
    load_dataset_records,
    prepare_target_dataset,
)
from app.modules.classification.experiments.experiments import (
    DEFAULT_EXPERIMENT_GRID,
    ArtifactExportBlockedError,
    ExperimentCandidateConfig,
    ExperimentDataError,
    ModelEligibilityPolicy,
    PreprocessingImpactReport,
    TargetExperimentReport,
    evaluate_preprocessing_impact,
    export_verified_artifact_bundle,
    run_linear_svm_experiment,
    split_prepared_dataset,
)
from app.modules.classification.experiments.exporter import save_artifact_bundle

__all__ = [
    "AnonymizationResult",
    "DatasetAuditReport",
    "DatasetFormatError",
    "DatasetRecord",
    "PreparedSample",
    "PreparedTargetDataset",
    "anonymize_text",
    "load_dataset_records",
    "audit_dataset",
    "prepare_target_dataset",
    "ArtifactExportBlockedError",
    "DEFAULT_EXPERIMENT_GRID",
    "ExperimentCandidateConfig",
    "ExperimentDataError",
    "ModelEligibilityPolicy",
    "PreprocessingImpactReport",
    "TargetExperimentReport",
    "evaluate_preprocessing_impact",
    "export_verified_artifact_bundle",
    "run_linear_svm_experiment",
    "split_prepared_dataset",
    "save_artifact_bundle",
]
