"""Reproducible Linear SVM + TF-IDF training, evaluation, preprocessing analysis, and artifact export.

Strictly reuses runtime components (`IndonesianTextPreprocessor`, `PreprocessingConfig`,
`save_artifact_bundle`, `ArtifactLoader`, `LinearSvmPipeline`) to guarantee zero training-serving
skew, zero raw confidence scores (D-09), and strict separation between MVP synthetic experiments
and verified production artifact exports.
"""

from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
import re
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple
import unicodedata

from sklearn.dummy import DummyClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    precision_recall_fscore_support,
)
from sklearn.model_selection import StratifiedGroupKFold, train_test_split
from sklearn.svm import LinearSVC

from app.core.config import settings
from app.modules.classification.experiments.exporter import save_artifact_bundle
from app.modules.classification.ml.loader import (
    ArtifactLoadReport,
    ArtifactLoader,
    ArtifactPaths,
    ModelLoadState,
)
from app.modules.classification.experiments.dataset import (
    PreprocessingMode,
    PreparedSample,
    PreparedTargetDataset,
    TargetName,
)
from app.modules.classification.ml.preprocessing import (
    IndonesianTextPreprocessor,
    PreprocessingConfig,
    _get_shared_stopwords,
)

DEFAULT_CAMPUS_DOMAIN_TERMS: Tuple[str, ...] = (
    "ukt",
    "krs",
    "sia",
    "sks",
    "dpm",
    "bem",
    "ormawa",
    "prodi",
    "fakultas",
    "wifi",
    "ac",
    "lab",
    "ppks",
    "beasiswa",
    "proyektor",
    "parkir",
    "koridor",
    "perbaikan",
    "pelayanan",
    "keamanan",
    "gedung",
    "listrik",
    "dosen",
    "transkrip",
    "jadwal",
    "keringanan",
    "pembayaran",
    "perpustakaan",
)

_RAW_NON_ALPHA_RE = re.compile(r"[^a-z\s]+")
_RAW_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]+")
_RAW_URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_RAW_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_RAW_SPACE_RE = re.compile(r"\s+")


class ExperimentDataError(ValueError):
    """Raised when a prepared dataset cannot support a valid leakage-free train/test experiment."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class ArtifactExportBlockedError(RuntimeError):
    """Raised when attempting to export an ineligible or unapproved artifact bundle."""

    def __init__(self, code: str, message: str, reasons: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.reasons = tuple(reasons)


@dataclass(frozen=True)
class ExperimentCandidateConfig:
    """Hyperparameter configuration for a single TF-IDF + LinearSVC candidate."""

    name: str
    ngram_range: Tuple[int, int] = (1, 1)
    min_df: int = 1
    max_df: float = 1.0
    sublinear_tf: bool = True
    c_value: float = 1.0
    class_weight: Optional[Literal["balanced"]] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "ngram_range": list(self.ngram_range),
            "min_df": self.min_df,
            "max_df": self.max_df,
            "sublinear_tf": self.sublinear_tf,
            "C": self.c_value,
            "class_weight": self.class_weight,
        }


DEFAULT_EXPERIMENT_GRID: Tuple[ExperimentCandidateConfig, ...] = (
    ExperimentCandidateConfig(
        name="tfidf_unigram_c1.0_unweighted",
        ngram_range=(1, 1),
        min_df=1,
        sublinear_tf=True,
        c_value=1.0,
        class_weight=None,
    ),
    ExperimentCandidateConfig(
        name="tfidf_unigram_c1.0_balanced",
        ngram_range=(1, 1),
        min_df=1,
        sublinear_tf=True,
        c_value=1.0,
        class_weight="balanced",
    ),
    ExperimentCandidateConfig(
        name="tfidf_bigram_c1.0_balanced",
        ngram_range=(1, 2),
        min_df=1,
        sublinear_tf=True,
        c_value=1.0,
        class_weight="balanced",
    ),
    ExperimentCandidateConfig(
        name="tfidf_bigram_c0.5_balanced",
        ngram_range=(1, 2),
        min_df=1,
        sublinear_tf=True,
        c_value=0.5,
        class_weight="balanced",
    ),
)


@dataclass(frozen=True)
class ModelEligibilityPolicy:
    """Strict scientific gate before a trained Linear SVM model may be approved for production."""

    min_total_samples: int = 60
    min_samples_per_class: int = 10
    min_test_samples_per_class: int = 2
    min_macro_f1: float = 0.70
    require_beat_majority_baseline: bool = True


@dataclass(frozen=True)
class ModelEligibilityDecision:
    is_eligible: bool
    blocking_reasons: Tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class ErrorAnalysisSample:
    """Anonymized misclassification record for error inspection (never contains raw PII)."""

    true_label: str
    predicted_label: str
    token_count: int
    preprocessed_preview: str
    source_ref: Optional[str] = None


@dataclass(frozen=True)
class BaselineEvaluationSummary:
    strategy: str
    majority_label: str
    accuracy: float
    macro_f1: float
    weighted_f1: float


@dataclass(frozen=True)
class CandidateEvaluationResult:
    """Complete evaluation report for one TF-IDF + LinearSVC candidate on the shared test split."""

    config: ExperimentCandidateConfig
    labels: Tuple[str, ...]
    accuracy: float
    macro_precision: float
    macro_recall: float
    macro_f1: float
    weighted_precision: float
    weighted_recall: float
    weighted_f1: float
    confusion_matrix: Tuple[Tuple[int, ...], ...]
    classification_report: Dict[str, Any]
    beats_majority_baseline: bool
    vocabulary_size: int
    error_samples: Tuple[ErrorAnalysisSample, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "config": self.config.to_dict(),
            "labels": list(self.labels),
            "accuracy": self.accuracy,
            "macro_precision": self.macro_precision,
            "macro_recall": self.macro_recall,
            "macro_f1": self.macro_f1,
            "weighted_precision": self.weighted_precision,
            "weighted_recall": self.weighted_recall,
            "weighted_f1": self.weighted_f1,
            "confusion_matrix": [list(row) for row in self.confusion_matrix],
            "classification_report": self.classification_report,
            "beats_majority_baseline": self.beats_majority_baseline,
            "vocabulary_size": self.vocabulary_size,
            "error_samples": [asdict(err) for err in self.error_samples],
        }


@dataclass(frozen=True)
class TargetExperimentReport:
    """Full reproducible experiment output for one classification target (`kategori`, `urgensi`, or `unit_tujuan`)."""

    target: TargetName
    random_state: int
    split_strategy: str
    train_count: int
    test_count: int
    train_class_distribution: Dict[str, int]
    test_class_distribution: Dict[str, int]
    group_overlap_count: int
    preprocessing_mode: PreprocessingMode
    preprocessing_config: Dict[str, Any]
    preprocessing_fingerprint: str
    contains_unverified_synthetic: bool
    baseline: BaselineEvaluationSummary
    candidates: Tuple[CandidateEvaluationResult, ...]
    best_candidate_name: str
    best_result: CandidateEvaluationResult
    eligibility: ModelEligibilityDecision

    def to_dict(self) -> Dict[str, Any]:
        return {
            "target": self.target,
            "random_state": self.random_state,
            "split_strategy": self.split_strategy,
            "train_count": self.train_count,
            "test_count": self.test_count,
            "train_class_distribution": self.train_class_distribution,
            "test_class_distribution": self.test_class_distribution,
            "group_overlap_count": self.group_overlap_count,
            "preprocessing_mode": self.preprocessing_mode,
            "preprocessing_config": self.preprocessing_config,
            "preprocessing_fingerprint": self.preprocessing_fingerprint,
            "contains_unverified_synthetic": self.contains_unverified_synthetic,
            "baseline": asdict(self.baseline),
            "candidates": [c.to_dict() for c in self.candidates],
            "best_candidate_name": self.best_candidate_name,
            "best_result": self.best_result.to_dict(),
            "eligibility": asdict(self.eligibility),
        }


def split_prepared_dataset(
    dataset: PreparedTargetDataset,
    *,
    test_size: float = 0.2,
    random_state: int = 42,
) -> Tuple[Tuple[PreparedSample, ...], Tuple[PreparedSample, ...], str]:
    """Perform leakage-safe stratified or group-stratified train/test split."""
    samples = list(dataset.samples)
    if len(samples) < 4:
        raise ExperimentDataError(
            "INSUFFICIENT_TOTAL_SAMPLES",
            f"Jumlah data target '{dataset.target}' terlalu sedikit ({len(samples)} < 4).",
        )

    labels = [s.label for s in samples]
    groups = [s.leakage_group_id for s in samples]
    class_counts = Counter(labels)

    if len(class_counts) < 2:
        raise ExperimentDataError(
            "INSUFFICIENT_DISTINCT_CLASSES",
            f"Target '{dataset.target}' hanya memiliki {len(class_counts)} kelas; minimal 2 kelas.",
        )

    min_class_n = min(class_counts.values())
    if min_class_n < 2:
        raise ExperimentDataError(
            "INSUFFICIENT_CLASS_SUPPORT_FOR_SPLIT",
            f"Setiap kelas pada target '{dataset.target}' minimal membutuhkan 2 sampel untuk stratified split.",
        )

    has_repeated_groups = len(set(groups)) < len(samples)
    if has_repeated_groups:
        # Count distinct groups per class so StratifiedGroupKFold can keep groups isolated
        groups_per_class: Dict[str, set[str]] = {}
        for s in samples:
            groups_per_class.setdefault(s.label, set()).add(s.leakage_group_id)
        min_groups_in_any_class = min(len(gset) for gset in groups_per_class.values())
        if min_groups_in_any_class < 2:
            raise ExperimentDataError(
                "INSUFFICIENT_DISTINCT_GROUPS_PER_CLASS",
                f"Target '{dataset.target}' memiliki kelas dengan <2 kelompok unik sehingga group split tidak valid.",
            )

        desired_splits = max(2, min(min_groups_in_any_class, round(1.0 / max(test_size, 0.05))))
        sgkf = StratifiedGroupKFold(
            n_splits=desired_splits,
            shuffle=True,
            random_state=random_state,
        )
        best_split = None
        best_score = None
        target_test_n = max(len(class_counts), round(len(samples) * test_size))
        for train_idx, test_idx in sgkf.split(samples, labels, groups):
            test_classes = {labels[i] for i in test_idx}
            train_classes = {labels[i] for i in train_idx}
            covers_all = (len(test_classes) == len(class_counts)) and (
                len(train_classes) == len(class_counts)
            )
            score = (0 if covers_all else 1, abs(len(test_idx) - target_test_n))
            if best_score is None or score < best_score:
                best_score = score
                best_split = (train_idx, test_idx)

        assert best_split is not None
        train_idx, test_idx = best_split
        train_samples = tuple(samples[i] for i in train_idx)
        test_samples = tuple(samples[i] for i in test_idx)
        split_strategy = f"stratified_group_kfold(n_splits={desired_splits})"
    else:
        effective_test_size: float | int = test_size
        if isinstance(test_size, float) and round(len(samples) * test_size) < len(class_counts):
            effective_test_size = len(class_counts)
        indices = list(range(len(samples)))
        train_idx, test_idx = train_test_split(
            indices,
            test_size=effective_test_size,
            stratify=labels,
            random_state=random_state,
        )
        train_samples = tuple(samples[i] for i in train_idx)
        test_samples = tuple(samples[i] for i in test_idx)
        split_strategy = f"stratified_holdout(test_size={effective_test_size})"

    train_groups = {s.leakage_group_id for s in train_samples}
    test_groups = {s.leakage_group_id for s in test_samples}
    if not train_groups.isdisjoint(test_groups):
        raise ExperimentDataError(
            "DATA_LEAKAGE_GROUP_OVERLAP",
            "Terdeteksi kebocoran grup antara data training dan testing.",
        )

    return train_samples, test_samples, split_strategy


def run_linear_svm_experiment(
    dataset: PreparedTargetDataset,
    *,
    candidates: Sequence[ExperimentCandidateConfig] = DEFAULT_EXPERIMENT_GRID,
    test_size: float = 0.2,
    random_state: int = 42,
    eligibility_policy: Optional[ModelEligibilityPolicy] = None,
    max_error_samples: int = 20,
) -> TargetExperimentReport:
    """Run deterministic Linear SVM + TF-IDF evaluation on a single leakage-safe split.

    Follows strict featurization ordering: `TfidfVectorizer` is fit ONLY on the training split.
    """
    if not candidates:
        raise ExperimentDataError("EMPTY_CANDIDATE_GRID", "Minimal satu konfigurasi kandidat wajib disediakan.")

    policy = eligibility_policy or ModelEligibilityPolicy()
    train_samples, test_samples, split_strategy = split_prepared_dataset(
        dataset,
        test_size=test_size,
        random_state=random_state,
    )

    x_train = [s.preprocessed_text for s in train_samples]
    y_train = [s.label for s in train_samples]
    x_test = [s.preprocessed_text for s in test_samples]
    y_test = [s.label for s in test_samples]

    ordered_labels = tuple(sorted(set(y_train) | set(y_test)))
    train_dist = dict(sorted(Counter(y_train).items()))
    test_dist = dict(sorted(Counter(y_test).items()))

    # 1. Deterministic majority-class baseline on exact same split
    dummy = DummyClassifier(strategy="most_frequent")
    dummy.fit([[0]] * len(y_train), y_train)
    dummy_preds = list(dummy.predict([[0]] * len(y_test)))
    _, _, dummy_macro_f1, _ = precision_recall_fscore_support(
        y_test,
        dummy_preds,
        labels=list(ordered_labels),
        average="macro",
        zero_division=0,
    )
    _, _, dummy_weighted_f1, _ = precision_recall_fscore_support(
        y_test,
        dummy_preds,
        labels=list(ordered_labels),
        average="weighted",
        zero_division=0,
    )
    baseline = BaselineEvaluationSummary(
        strategy="most_frequent",
        majority_label=str(dummy_preds[0]) if dummy_preds else "",
        accuracy=round(float(accuracy_score(y_test, dummy_preds)), 4),
        macro_f1=round(float(dummy_macro_f1), 4),
        weighted_f1=round(float(dummy_weighted_f1), 4),
    )

    use_lowercase = dataset.preprocessing_mode == "experiment_raw"
    token_pattern = r"(?u)\b\w\w+\b" if use_lowercase else r"(?u)\b\w+\b"

    # 2. Evaluate all TF-IDF + LinearSVC candidates on exact same split (zero leakage!)
    results: List[CandidateEvaluationResult] = []
    for cfg in candidates:
        vectorizer = TfidfVectorizer(
            ngram_range=cfg.ngram_range,
            min_df=cfg.min_df,
            max_df=cfg.max_df,
            sublinear_tf=cfg.sublinear_tf,
            lowercase=use_lowercase,
            token_pattern=token_pattern,
        )
        # STRICT FEATURIZATION ORDERING: fit ONLY on train, transform test independently
        x_train_vec = vectorizer.fit_transform(x_train)
        x_test_vec = vectorizer.transform(x_test)

        clf = LinearSVC(
            C=cfg.c_value,
            class_weight=cfg.class_weight,
            random_state=random_state,
        )
        clf.fit(x_train_vec, y_train)
        y_pred = list(clf.predict(x_test_vec))

        acc = float(accuracy_score(y_test, y_pred))
        m_prec, m_rec, m_f1, _ = precision_recall_fscore_support(
            y_test,
            y_pred,
            labels=list(ordered_labels),
            average="macro",
            zero_division=0,
        )
        w_prec, w_rec, w_f1, _ = precision_recall_fscore_support(
            y_test,
            y_pred,
            labels=list(ordered_labels),
            average="weighted",
            zero_division=0,
        )
        cm = confusion_matrix(y_test, y_pred, labels=list(ordered_labels))
        cls_rep = classification_report(
            y_test,
            y_pred,
            labels=list(ordered_labels),
            output_dict=True,
            zero_division=0,
        )

        errors: List[ErrorAnalysisSample] = []
        for sample, pred_label in zip(test_samples, y_pred):
            if pred_label != sample.label and len(errors) < max_error_samples:
                tokens = sample.preprocessed_text.split()
                errors.append(
                    ErrorAnalysisSample(
                        true_label=sample.label,
                        predicted_label=str(pred_label),
                        token_count=len(tokens),
                        preprocessed_preview=" ".join(tokens[:20]),
                        source_ref=sample.source_ref,
                    )
                )

        beats_baseline = (float(m_f1) > baseline.macro_f1) and (acc >= baseline.accuracy)
        results.append(
            CandidateEvaluationResult(
                config=cfg,
                labels=ordered_labels,
                accuracy=round(acc, 4),
                macro_precision=round(float(m_prec), 4),
                macro_recall=round(float(m_rec), 4),
                macro_f1=round(float(m_f1), 4),
                weighted_precision=round(float(w_prec), 4),
                weighted_recall=round(float(w_rec), 4),
                weighted_f1=round(float(w_f1), 4),
                confusion_matrix=tuple(tuple(int(v) for v in row) for row in cm.tolist()),
                classification_report=cls_rep,
                beats_majority_baseline=beats_baseline,
                vocabulary_size=len(vectorizer.vocabulary_),
                error_samples=tuple(errors),
            )
        )

    # Select best candidate primarily by macro_f1 (never accuracy alone!)
    best_result = max(
        results,
        key=lambda r: (r.macro_f1, r.weighted_f1, r.accuracy),
    )

    # 3. Evaluate strict eligibility gate
    blocking: List[str] = []
    total_n = len(dataset.samples)
    if total_n < policy.min_total_samples:
        blocking.append(f"TOTAL_SAMPLES_BELOW_MIN({total_n}<{policy.min_total_samples})")
    full_counts = dataset.class_distribution
    min_full = min(full_counts.values()) if full_counts else 0
    if min_full < policy.min_samples_per_class:
        blocking.append(f"MIN_CLASS_SAMPLES_BELOW_MIN({min_full}<{policy.min_samples_per_class})")
    min_test = min((test_dist.get(lbl, 0) for lbl in ordered_labels), default=0)
    if min_test < policy.min_test_samples_per_class:
        blocking.append(f"MIN_TEST_SUPPORT_BELOW_MIN({min_test}<{policy.min_test_samples_per_class})")
    if best_result.macro_f1 < policy.min_macro_f1:
        blocking.append(f"MACRO_F1_BELOW_THRESHOLD({best_result.macro_f1:.4f}<{policy.min_macro_f1:.4f})")
    if policy.require_beat_majority_baseline and not best_result.beats_majority_baseline:
        blocking.append("DOES_NOT_BEAT_MAJORITY_BASELINE")

    group_overlap = len(
        {s.leakage_group_id for s in train_samples} & {s.leakage_group_id for s in test_samples}
    )

    return TargetExperimentReport(
        target=dataset.target,
        random_state=random_state,
        split_strategy=split_strategy,
        train_count=len(train_samples),
        test_count=len(test_samples),
        train_class_distribution=train_dist,
        test_class_distribution=test_dist,
        group_overlap_count=group_overlap,
        preprocessing_mode=dataset.preprocessing_mode,
        preprocessing_config=dataset.preprocessing_config.to_dict(),
        preprocessing_fingerprint=dataset.preprocessing_config.fingerprint(),
        contains_unverified_synthetic=dataset.contains_unverified_synthetic,
        baseline=baseline,
        candidates=tuple(results),
        best_candidate_name=best_result.config.name,
        best_result=best_result,
        eligibility=ModelEligibilityDecision(
            is_eligible=len(blocking) == 0,
            blocking_reasons=tuple(blocking),
        ),
    )


# ===========================================================================
# Preprocessing Diagnostic & Impact Analysis (Non-Mutating)
# ===========================================================================


@dataclass(frozen=True)
class StemStopwordCollision:
    """Word that survived pre-stem stopword filtering but was removed after PySastrawi stemming."""

    original_token: str
    stemmed_token: str
    occurrences: int


@dataclass(frozen=True)
class CampusTermOutcome:
    """Exact transformation and retention status of a campus-domain token."""

    term: str
    output: str
    retained: bool
    reason: str


@dataclass(frozen=True)
class PreprocessingImpactReport:
    """Diagnostic analysis of IndonesianTextPreprocessor (PySastrawi stemming & stopwords)."""

    preprocessing_config: Dict[str, Any]
    preprocessing_fingerprint: str
    documents_analyzed: int
    empty_after_preprocessing: int
    total_raw_tokens: int
    total_retained_tokens: int
    token_retention_rate: float
    removed_pre_stem_stopwords: int
    removed_post_stem_stopwords: int
    removed_short_tokens: int
    stem_stopword_collisions: Tuple[StemStopwordCollision, ...]
    campus_domain_audit: Tuple[CampusTermOutcome, ...]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _extract_raw_tokens(text: str, config: PreprocessingConfig) -> List[str]:
    cleaned = unicodedata.normalize("NFKC", text)
    if config.lowercase:
        cleaned = cleaned.lower()
    if config.strip_urls_and_emails:
        cleaned = _RAW_URL_RE.sub(" ", cleaned)
        cleaned = _RAW_EMAIL_RE.sub(" ", cleaned)
    if config.remove_digits:
        cleaned = _RAW_NON_ALPHA_RE.sub(" ", cleaned)
    else:
        cleaned = _RAW_NON_ALNUM_RE.sub(" ", cleaned)
    cleaned = _RAW_SPACE_RE.sub(" ", cleaned).strip()
    return cleaned.split(" ") if cleaned else []


def evaluate_preprocessing_impact(
    texts: Sequence[str],
    *,
    config: Optional[PreprocessingConfig] = None,
    campus_terms: Sequence[str] = DEFAULT_CAMPUS_DOMAIN_TERMS,
) -> PreprocessingImpactReport:
    """Inspect PySastrawi stemming, stopword collisions, and campus term survival without mutating pipeline."""
    cfg = config or PreprocessingConfig()
    prep = IndonesianTextPreprocessor(cfg)
    stopwords = _get_shared_stopwords() if cfg.remove_stopwords else frozenset()

    total_raw_tokens = 0
    total_retained_tokens = 0
    empty_after = 0
    removed_pre_stop = 0
    removed_post_stop = 0
    removed_short = 0
    collisions_counter: Counter[Tuple[str, str]] = Counter()

    for doc in texts:
        raw_tokens = _extract_raw_tokens(doc or "", cfg)
        total_raw_tokens += len(raw_tokens)
        kept = 0
        for tok in raw_tokens:
            if len(tok) < cfg.min_token_length:
                removed_short += 1
                continue
            if stopwords and tok in stopwords:
                removed_pre_stop += 1
                continue
            stemmed = prep._stem_token(tok) if cfg.use_stemming else tok
            if not stemmed or len(stemmed) < cfg.min_token_length:
                removed_short += 1
                continue
            if stopwords and stemmed in stopwords:
                removed_post_stop += 1
                collisions_counter[(tok, stemmed)] += 1
                continue
            kept += 1
        total_retained_tokens += kept
        if kept == 0:
            empty_after += 1

    campus_outcomes: List[CampusTermOutcome] = []
    for term in campus_terms:
        norm = term.strip().lower()
        out = prep.preprocess_text(norm)
        if out:
            reason = "retained_unchanged" if out == norm else f"stemmed_to:{out}"
            campus_outcomes.append(
                CampusTermOutcome(term=norm, output=out, retained=True, reason=reason)
            )
        else:
            if len(norm) < cfg.min_token_length:
                reason = "dropped_min_token_length"
            elif stopwords and norm in stopwords:
                reason = "dropped_pre_stem_stopword"
            else:
                stem = prep._stem_token(norm) if cfg.use_stemming else norm
                if stopwords and stem in stopwords:
                    reason = f"dropped_post_stem_stopword:{stem}"
                else:
                    reason = "dropped_other"
            campus_outcomes.append(
                CampusTermOutcome(term=norm, output="", retained=False, reason=reason)
            )

    collisions = tuple(
        StemStopwordCollision(original_token=orig, stemmed_token=stem, occurrences=cnt)
        for (orig, stem), cnt in sorted(
            collisions_counter.items(),
            key=lambda kv: (-kv[1], kv[0][0]),
        )
    )
    retention_rate = (
        round(total_retained_tokens / total_raw_tokens, 4) if total_raw_tokens > 0 else 0.0
    )

    return PreprocessingImpactReport(
        preprocessing_config=cfg.to_dict(),
        preprocessing_fingerprint=cfg.fingerprint(),
        documents_analyzed=len(texts),
        empty_after_preprocessing=empty_after,
        total_raw_tokens=total_raw_tokens,
        total_retained_tokens=total_retained_tokens,
        token_retention_rate=retention_rate,
        removed_pre_stem_stopwords=removed_pre_stop,
        removed_post_stem_stopwords=removed_post_stop,
        removed_short_tokens=removed_short,
        stem_stopword_collisions=collisions,
        campus_domain_audit=tuple(campus_outcomes),
    )


# ===========================================================================
# Controlled Artifact Export (Strictly Gated; Never Auto-Overwrites Production `ml/`)
# ===========================================================================


def _is_inside_production_ml_dir(target_dir: Path) -> bool:
    prod_ml = settings.ML_ARTIFACTS_DIR.resolve()
    resolved_target = target_dir.resolve()
    return resolved_target == prod_ml or prod_ml in resolved_target.parents


def export_verified_artifact_bundle(
    output_dir: Path,
    *,
    model_version: str,
    category_dataset: Optional[PreparedTargetDataset] = None,
    category_report: Optional[TargetExperimentReport] = None,
    priority_dataset: Optional[PreparedTargetDataset] = None,
    priority_report: Optional[TargetExperimentReport] = None,
    target_unit_dataset: Optional[PreparedTargetDataset] = None,
    target_unit_report: Optional[TargetExperimentReport] = None,
    random_state: int = 42,
    allow_production_export: bool = False,
    allow_ineligible_export: bool = False,
) -> ArtifactLoadReport:
    """Fit final TF-IDF + LinearSVC bundle using chosen configs, save via `save_artifact_bundle()`,
    and verify round-trip loading via `ArtifactLoader`.

    Strictly separates experiment policy from production export policy:
    - Refuses to write to operational `artifacts/` unless BOTH eligibility checks pass AND
      `allow_production_export=True`.
    - Strictly blocks exporting unverified/synthetic (`is_verified=False`) datasets to production
      (or without `allow_ineligible_export=True`), regardless of `allow_unverified_synthetic`.
    """
    provided_datasets = [
        ds
        for ds in (category_dataset, priority_dataset, target_unit_dataset)
        if ds is not None
    ]
    if not provided_datasets:
        raise ArtifactExportBlockedError(
            "NO_TARGET_PROVIDED",
            "Minimal satu target (kategori, urgensi, atau unit_tujuan) harus disediakan untuk ekspor artifact.",
        )

    is_prod_target = _is_inside_production_ml_dir(output_dir)
    if is_prod_target and not allow_production_export:
        raise ArtifactExportBlockedError(
            "PRODUCTION_EXPORT_LOCKED",
            "Ekspor ke direktori operasional `artifacts/` dikunci secara default (allow_production_export=False).",
        )

    # Separate production export eligibility: NEVER allow unverified/synthetic datasets in production
    unverified_reasons = [
        f"{ds.target}:UNVERIFIED_OR_SYNTHETIC_DATA"
        for ds in provided_datasets
        if not ds.is_production_export_eligible
    ]
    if unverified_reasons and (is_prod_target or not allow_ineligible_export):
        raise ArtifactExportBlockedError(
            "UNVERIFIED_DATASET_EXPORT_BLOCKED",
            "Ekspor artifact ditolak karena dataset mengandung data belum terverifikasi (`is_verified=False`).",
            reasons=unverified_reasons,
        )

    # Enforce model evaluation eligibility gates strictly
    blockers: List[str] = []
    if category_report is not None and not category_report.eligibility.is_eligible:
        blockers.extend(f"kategori:{r}" for r in category_report.eligibility.blocking_reasons)
    if priority_report is not None and not priority_report.eligibility.is_eligible:
        blockers.extend(f"urgensi:{r}" for r in priority_report.eligibility.blocking_reasons)
    if target_unit_report is not None and not target_unit_report.eligibility.is_eligible:
        blockers.extend(f"unit_tujuan:{r}" for r in target_unit_report.eligibility.blocking_reasons)

    if blockers and (is_prod_target or not allow_ineligible_export):
        raise ArtifactExportBlockedError(
            "MODEL_NOT_ELIGIBLE_FOR_EXPORT",
            "Model belum memenuhi ambang kelayakan evaluasi sehingga ekspor artifact ditolak.",
            reasons=blockers,
        )

    # Ensure preprocessing config and mode parity across targets
    configs = [ds.preprocessing_config for ds in provided_datasets]
    modes = {ds.preprocessing_mode for ds in provided_datasets}
    base_prep_config = configs[0]
    if any(cfg.fingerprint() != base_prep_config.fingerprint() for cfg in configs[1:]) or len(modes) > 1:
        raise ArtifactExportBlockedError(
            "PREPROCESSING_CONFIG_MISMATCH",
            "Konfigurasi preprocessing antar target tidak identik.",
        )

    # Select shared TF-IDF hyperparameters from primary eligible report
    primary_cfg = (
        category_report.best_result.config
        if category_report is not None
        else (
            priority_report.best_result.config
            if priority_report is not None
            else (
                target_unit_report.best_result.config
                if target_unit_report is not None
                else DEFAULT_EXPERIMENT_GRID[0]
            )
        )
    )

    # Fit shared TF-IDF vectorizer over the union of verified anonymized training documents
    corpus_texts: List[str] = []
    seen_texts: set[str] = set()
    for ds in provided_datasets:
        for s in ds.samples:
            if s.preprocessed_text not in seen_texts:
                seen_texts.add(s.preprocessed_text)
                corpus_texts.append(s.preprocessed_text)

    use_lowercase = next(iter(modes)) == "experiment_raw"
    vectorizer = TfidfVectorizer(
        ngram_range=primary_cfg.ngram_range,
        min_df=primary_cfg.min_df,
        max_df=primary_cfg.max_df,
        sublinear_tf=primary_cfg.sublinear_tf,
        lowercase=use_lowercase,
        token_pattern=r"(?u)\b\w\w+\b" if use_lowercase else r"(?u)\b\w+\b",
    )
    vectorizer.fit(corpus_texts)

    def _fit_target(
        ds: Optional[PreparedTargetDataset],
        rep: Optional[TargetExperimentReport],
    ) -> Optional[LinearSVC]:
        if ds is None:
            return None
        cfg = rep.best_result.config if rep is not None else primary_cfg
        x_mat = vectorizer.transform([s.preprocessed_text for s in ds.samples])
        y_vec = [s.label for s in ds.samples]
        est = LinearSVC(
            C=cfg.c_value,
            class_weight=cfg.class_weight,
            random_state=random_state,
        )
        est.fit(x_mat, y_vec)
        return est

    category_model = _fit_target(category_dataset, category_report)
    priority_model = _fit_target(priority_dataset, priority_report)
    target_unit_model = _fit_target(target_unit_dataset, target_unit_report)

    save_artifact_bundle(
        output_dir,
        model_version=model_version,
        vectorizer=vectorizer,
        category_model=category_model,
        priority_model=priority_model,
        target_unit_model=target_unit_model,
        preprocessing_config=base_prep_config,
    )

    # Round-trip verification with production ArtifactLoader (SHA-256 + schema + dims + classes)
    paths = ArtifactPaths(
        artifacts_dir=output_dir,
        manifest_path=output_dir / "manifest.json",
        tfidf_path=output_dir / "tfidf_vectorizer.joblib",
        category_model_path=output_dir / "svm_kategori.joblib",
        priority_model_path=output_dir / "svm_prioritas.joblib",
        target_unit_model_path=output_dir / "svm_unit_tujuan.joblib",
        enable_target_unit=target_unit_model is not None,
        verify_checksums=True,
    )
    load_report = ArtifactLoader.load(paths)
    if load_report.state not in {ModelLoadState.READY, ModelLoadState.DEGRADED}:
        raise ArtifactExportBlockedError(
            "EXPORTED_ARTIFACT_VERIFICATION_FAILED",
            f"Verifikasi round-trip ArtifactLoader gagal: {load_report.error_code}",
        )
    return load_report
