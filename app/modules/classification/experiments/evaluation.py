"""Reproducible out-of-sample technical evaluation for the 3-target Linear SVM + TF-IDF pipeline.

Evaluates the active `experiment_raw` configuration against `IndonesianTextPreprocessor`
(`sastrawi_v1`) on identical stratified hold-out and 5-fold cross-validation splits for all
three canonical targets (`kategori`, `urgensi`, `unit_tujuan`), while preserving strict
`is_verified=False` governance and zero raw PII/text in persisted reports.
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import statistics
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple

from sklearn.calibration import CalibratedClassifierCV
from sklearn.dummy import DummyClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    precision_recall_fscore_support,
)
from sklearn.model_selection import StratifiedKFold, train_test_split
from sklearn.svm import LinearSVC

from app.core.config import settings
from app.modules.classification.experiments.dataset import (
    DatasetRecord,
    PreprocessingMode,
    TargetName,
    audit_dataset,
    load_dataset_records,
)
from app.modules.classification.experiments.experiments import (
    PreprocessingImpactReport,
    evaluate_preprocessing_impact,
)
from app.modules.classification.ml.constants import (
    CANONICAL_CATEGORY_NAMES,
    CANONICAL_TARGET_UNITS,
    CANONICAL_URGENCY_LABELS,
)
from app.modules.classification.ml.preprocessing import (
    IndonesianTextPreprocessor,
    PreprocessingConfig,
    anonymize_text,
    preprocess_raw_experiment_text,
)

DEFAULT_DATASET_PATH: Path = (
    settings.ML_ARTIFACTS_DIR / "dataset" / "dataset_aspirasi_ums_full.csv"
)
DEFAULT_EVALUATION_REPORT_PATH: Path = (
    settings.ML_ARTIFACTS_DIR / "evaluation_report.json"
)


@dataclass(frozen=True)
class HoldoutMetricsSummary:
    """Complete out-of-sample metrics on the stratified hold-out test split."""

    train_count: int
    test_count: int
    vocabulary_size: int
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


@dataclass(frozen=True)
class CrossValidationSummary:
    """Out-of-sample stratified k-fold cross-validation summary (fit strictly per fold)."""

    n_splits: int
    accuracy_mean: float
    accuracy_std: float
    macro_f1_mean: float
    macro_f1_std: float
    weighted_f1_mean: float
    weighted_f1_std: float
    fold_accuracies: Tuple[float, ...]
    fold_macro_f1s: Tuple[float, ...]


@dataclass(frozen=True)
class TargetModeEvaluation:
    """Paired hold-out + CV evaluation for one `(target, preprocessing_mode)` pair."""

    target: TargetName
    preprocessing_mode: PreprocessingMode
    preprocessing_fingerprint: str
    baseline_majority_accuracy: float
    baseline_majority_macro_f1: float
    holdout: HoldoutMetricsSummary
    cross_validation: CrossValidationSummary


def _build_mode_config(mode: PreprocessingMode) -> PreprocessingConfig:
    if mode == "experiment_raw":
        return PreprocessingConfig(
            version="experiment-tfidf-raw-v1",
            lowercase=True,
            strip_urls_and_emails=False,
            remove_digits=False,
            remove_stopwords=False,
            use_stemming=False,
            min_token_length=2,
            title_repeat=1,
        )
    return PreprocessingConfig()


def _prepare_text_for_mode(
    rec: DatasetRecord,
    *,
    mode: PreprocessingMode,
    sastrawi_prep: IndonesianTextPreprocessor,
) -> str:
    anon_j = anonymize_text(rec.judul).text
    anon_i = anonymize_text(rec.isi).text
    if mode == "experiment_raw":
        text, _ = preprocess_raw_experiment_text(
            anon_j,
            anon_i,
            title_repeat=1,
            anonymize_pii=False,
        )
        return text
    return sastrawi_prep.preprocess_aspiration(anon_j, anon_i)


def _extract_label(rec: DatasetRecord, target: TargetName) -> Optional[str]:
    if target == "kategori":
        return rec.kategori
    if target == "urgensi":
        return rec.urgensi
    return rec.unit_tujuan


def _build_vectorizer_and_clf(
    *,
    mode: PreprocessingMode,
    min_df: int,
    random_state: int,
    use_calibrated_cv: bool,
    cv_folds: int,
) -> Tuple[TfidfVectorizer, Any]:
    use_lowercase = mode == "experiment_raw"
    vectorizer = TfidfVectorizer(
        ngram_range=(1, 2),
        min_df=min_df,
        max_df=1.0,
        sublinear_tf=True,
        norm="l2",
        lowercase=use_lowercase,
        token_pattern=r"(?u)\b\w\w+\b" if use_lowercase else r"(?u)\b\w+\b",
    )
    base_svc = LinearSVC(
        C=1.0,
        class_weight="balanced",
        random_state=random_state,
    )
    if use_calibrated_cv:
        clf: Any = CalibratedClassifierCV(
            estimator=base_svc,
            cv=cv_folds,
            method="sigmoid",
        )
    else:
        clf = base_svc
    return vectorizer, clf


def _evaluate_single_split(
    x_train: Sequence[str],
    y_train: Sequence[str],
    x_test: Sequence[str],
    y_test: Sequence[str],
    *,
    ordered_labels: Tuple[str, ...],
    mode: PreprocessingMode,
    min_df: int,
    random_state: int,
    use_calibrated_cv: bool,
) -> Tuple[HoldoutMetricsSummary, float, float]:
    # Majority-class baseline on exact same split
    dummy = DummyClassifier(strategy="most_frequent")
    dummy.fit([[0]] * len(y_train), list(y_train))
    dummy_preds = list(dummy.predict([[0]] * len(y_test)))
    dummy_acc = round(float(accuracy_score(y_test, dummy_preds)), 4)
    _, _, dummy_mf1, _ = precision_recall_fscore_support(
        y_test,
        dummy_preds,
        labels=list(ordered_labels),
        average="macro",
        zero_division=0,
    )

    min_train_class = min(Counter(y_train).values()) if y_train else 0
    safe_cal = use_calibrated_cv and min_train_class >= 3
    cal_folds = min(3, min_train_class) if safe_cal else 2
    vec, clf = _build_vectorizer_and_clf(
        mode=mode,
        min_df=min_df,
        random_state=random_state,
        use_calibrated_cv=safe_cal,
        cv_folds=cal_folds,
    )

    x_train_mat = vec.fit_transform(list(x_train))
    x_test_mat = vec.transform(list(x_test))
    clf.fit(x_train_mat, list(y_train))
    y_pred = list(clf.predict(x_test_mat))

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

    summary = HoldoutMetricsSummary(
        train_count=len(x_train),
        test_count=len(x_test),
        vocabulary_size=len(vec.vocabulary_),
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
    )
    return summary, dummy_acc, round(float(dummy_mf1), 4)


def run_reproducible_benchmark(
    records: Sequence[DatasetRecord],
    *,
    test_size: float = 0.2,
    n_splits: int = 5,
    random_state: int = 42,
    min_df: int = 2,
    use_calibrated_cv: bool = True,
    valid_categories: Sequence[str] = CANONICAL_CATEGORY_NAMES,
    valid_urgencies: Sequence[str] = CANONICAL_URGENCY_LABELS,
    valid_target_units: Sequence[str] = CANONICAL_TARGET_UNITS,
    allow_unverified_synthetic: bool = True,
) -> Dict[str, Any]:
    """Run deterministic out-of-sample evaluation across all 3 targets and both preprocessing modes."""
    sastrawi_cfg = _build_mode_config("sastrawi_v1")
    raw_cfg = _build_mode_config("experiment_raw")
    sastrawi_prep = IndonesianTextPreprocessor(sastrawi_cfg)

    audit = audit_dataset(
        records,
        valid_categories=valid_categories,
        valid_urgencies=valid_urgencies,
        valid_target_units=valid_target_units,
        preprocessor=sastrawi_prep,
        min_samples_per_class=2,
        allow_unverified_synthetic=allow_unverified_synthetic,
    )

    # Filter records consistently so `experiment_raw` and `sastrawi_v1` share identical splits
    eligible_rows: List[Tuple[DatasetRecord, str, str]] = []
    for rec in records:
        is_syn = (rec.source_type or "").strip().lower() == "synthetic_llm_assisted"
        if not rec.is_verified and not (allow_unverified_synthetic and is_syn):
            continue
        if not (rec.kategori and rec.urgensi and rec.unit_tujuan):
            continue
        raw_txt = _prepare_text_for_mode(
            rec, mode="experiment_raw", sastrawi_prep=sastrawi_prep
        )
        sas_txt = _prepare_text_for_mode(
            rec, mode="sastrawi_v1", sastrawi_prep=sastrawi_prep
        )
        if not raw_txt or not sas_txt:
            continue
        eligible_rows.append((rec, raw_txt, sas_txt))

    if len(eligible_rows) < 10:
        raise ValueError(
            f"Jumlah baris layak evaluasi terlalu sedikit ({len(eligible_rows)} < 10)."
        )

    modes: Tuple[PreprocessingMode, ...] = ("experiment_raw", "sastrawi_v1")
    targets: Tuple[TargetName, ...] = ("kategori", "urgensi", "unit_tujuan")

    evaluations: Dict[str, Dict[str, Any]] = {}
    for target in targets:
        labels_all = [str(_extract_label(row[0], target)).strip() for row in eligible_rows]
        ordered_labels = tuple(sorted(set(labels_all)))
        indices = list(range(len(eligible_rows)))
        train_idx, test_idx = train_test_split(
            indices,
            test_size=test_size,
            stratify=labels_all,
            random_state=random_state,
        )

        min_class_n = min(Counter(labels_all).values())
        effective_splits = max(2, min(n_splits, min_class_n))
        skf = StratifiedKFold(
            n_splits=effective_splits,
            shuffle=True,
            random_state=random_state,
        )
        cv_folds_idx = list(skf.split(indices, labels_all))

        evaluations[target] = {}
        for mode in modes:
            texts_all = [row[1] if mode == "experiment_raw" else row[2] for row in eligible_rows]
            x_train = [texts_all[i] for i in train_idx]
            y_train = [labels_all[i] for i in train_idx]
            x_test = [texts_all[i] for i in test_idx]
            y_test = [labels_all[i] for i in test_idx]

            holdout_summary, dummy_acc, dummy_mf1 = _evaluate_single_split(
                x_train,
                y_train,
                x_test,
                y_test,
                ordered_labels=ordered_labels,
                mode=mode,
                min_df=min_df,
                random_state=random_state,
                use_calibrated_cv=use_calibrated_cv,
            )

            fold_accs: List[float] = []
            fold_mf1s: List[float] = []
            fold_wf1s: List[float] = []
            for f_tr, f_te in cv_folds_idx:
                f_summary, _, _ = _evaluate_single_split(
                    [texts_all[i] for i in f_tr],
                    [labels_all[i] for i in f_tr],
                    [texts_all[i] for i in f_te],
                    [labels_all[i] for i in f_te],
                    ordered_labels=ordered_labels,
                    mode=mode,
                    min_df=min_df,
                    random_state=random_state,
                    use_calibrated_cv=use_calibrated_cv,
                )
                fold_accs.append(f_summary.accuracy)
                fold_mf1s.append(f_summary.macro_f1)
                fold_wf1s.append(f_summary.weighted_f1)

            cv_summary = CrossValidationSummary(
                n_splits=effective_splits,
                accuracy_mean=round(statistics.mean(fold_accs), 4),
                accuracy_std=round(statistics.pstdev(fold_accs), 4),
                macro_f1_mean=round(statistics.mean(fold_mf1s), 4),
                macro_f1_std=round(statistics.pstdev(fold_mf1s), 4),
                weighted_f1_mean=round(statistics.mean(fold_wf1s), 4),
                weighted_f1_std=round(statistics.pstdev(fold_wf1s), 4),
                fold_accuracies=tuple(fold_accs),
                fold_macro_f1s=tuple(fold_mf1s),
            )

            mode_cfg = raw_cfg if mode == "experiment_raw" else sastrawi_cfg
            target_eval = TargetModeEvaluation(
                target=target,
                preprocessing_mode=mode,
                preprocessing_fingerprint=mode_cfg.fingerprint(),
                baseline_majority_accuracy=dummy_acc,
                baseline_majority_macro_f1=dummy_mf1,
                holdout=holdout_summary,
                cross_validation=cv_summary,
            )
            evaluations[target][mode] = asdict(target_eval)

    prep_impact: PreprocessingImpactReport = evaluate_preprocessing_impact(
        [row[1] for row in eligible_rows],
        config=sastrawi_cfg,
    )

    return {
        "schema_version": "1.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "random_state": random_state,
        "test_size": test_size,
        "cv_n_splits": n_splits,
        "min_df": min_df,
        "calibrated_linear_svc": use_calibrated_cv,
        "dataset_governance": {
            "total_rows": audit.total_rows,
            "evaluated_rows": len(eligible_rows),
            "verified_rows": audit.verified_rows,
            "unverified_rows": audit.unverified_rows,
            "synthetic_rows": audit.synthetic_rows,
            "unit_needs_review_rows": audit.unit_needs_review_rows,
            "is_verified_preserved_false": audit.verified_rows == 0,
            "dataset_audit_blocking_reasons": list(audit.blocking_reasons),
        },
        "limitations": [
            "Seluruh korpus acuan berstatus source_type='synthetic_llm_assisted' dan is_verified=False; metrik bukan bukti performa generalisasi pada data aspirasi asli mahasiswa UMS.",
            "Terdapat 69/1800 baris dengan unit_status='needs_review' pada korpus sintetis dan ketimpangan distribusi kelas unit_tujuan (40 hingga 230 sampel per kelas).",
            "Setiap baris memiliki skenario unik dan generation_id berkorespondensi 1:1 dengan kategori, sehingga evaluasi out-of-sample menggunakan stratified hold-out dan StratifiedKFold.",
            "Preprocessing PySastrawi (sastrawi_v1) memiliki kolisi stemming-stopword (mis. 'perbaikan' -> 'baik' terhapus sebagai stopword) sehingga tidak dipilih otomatis menggantikan model runtime tanpa uji korpus riil.",
        ],
        "preprocessing_comparison_summary": {
            mode: {
                target: {
                    "holdout_accuracy": evaluations[target][mode]["holdout"]["accuracy"],
                    "holdout_macro_f1": evaluations[target][mode]["holdout"]["macro_f1"],
                    "holdout_weighted_f1": evaluations[target][mode]["holdout"]["weighted_f1"],
                    "cv_macro_f1_mean": evaluations[target][mode]["cross_validation"]["macro_f1_mean"],
                    "vocabulary_size": evaluations[target][mode]["holdout"]["vocabulary_size"],
                }
                for target in targets
            }
            for mode in modes
        },
        "pysastrawi_preprocessing_diagnostics": prep_impact.to_dict(),
        "targets": evaluations,
    }


def save_evaluation_report(
    report: Dict[str, Any],
    output_path: Path = DEFAULT_EVALUATION_REPORT_PATH,
) -> Path:
    """Persist aggregate non-PII technical evaluation metrics to JSON."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return output_path


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run reproducible 3-target Linear SVM + TF-IDF evaluation."
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=DEFAULT_DATASET_PATH,
        help="Path to dataset CSV/JSONL",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_EVALUATION_REPORT_PATH,
        help="Output JSON report path",
    )
    parser.add_argument("--random-state", type=int, default=42)
    parser.add_argument("--test-size", type=float, default=0.2)
    parser.add_argument("--cv-splits", type=int, default=5)
    parser.add_argument("--min-df", type=int, default=2)
    args = parser.parse_args(argv)

    records = load_dataset_records(args.dataset)
    report = run_reproducible_benchmark(
        records,
        test_size=args.test_size,
        n_splits=args.cv_splits,
        random_state=args.random_state,
        min_df=args.min_df,
        use_calibrated_cv=True,
        allow_unverified_synthetic=True,
    )
    out = save_evaluation_report(report, args.output)
    print(f"Evaluation report written to {out}")
    print(json.dumps(report["preprocessing_comparison_summary"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
