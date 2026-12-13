"""Dataset schema validation, anonymization, auditing, and leakage-safe preparation for ML experiments.

Designed strictly for Linear SVM + TF-IDF experiments over student aspiration corpora:
- Rejects forbidden raw PII columns during ingestion (nama/nim/email/wa/kode_akses/ip_hash).
- Anonymizes residual inline PII (UMS NIM, student/general email, URL, Indonesian WhatsApp/phone).
- Preserves `is_verified=False` strictly for unverified/synthetic rows; MVP experiments must
  explicitly opt in via `allow_unverified_synthetic=True`, while production export requires
  `is_verified=True` ground truth.
- Validates category labels dynamically against active master `kategori` names, urgency labels
  against `CANONICAL_URGENCY_LABELS`, and target units against `CANONICAL_TARGET_UNITS`.
- Detects empty rows, exact duplicates, post-preprocessing near-duplicates, conflicting labels,
  and computes leakage-prevention group keys before train/test splitting.
"""

from collections import Counter, defaultdict
import csv
from dataclasses import asdict, dataclass, field
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Literal, Optional, Sequence, Set, Tuple

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.modules.classification.ml.constants import (
    CANONICAL_TARGET_UNITS,
    CANONICAL_URGENCY_LABELS,
)
from app.modules.classification.ml.preprocessing import (
    AnonymizationResult,
    IndonesianTextPreprocessor,
    PreprocessingConfig,
    anonymize_text,
    combine_aspiration_text,
    preprocess_raw_experiment_text,
)

TargetName = Literal["kategori", "urgensi", "unit_tujuan"]
PreprocessingMode = Literal["sastrawi_v1", "experiment_raw"]
SYNTHETIC_SOURCE_TYPE = "synthetic_llm_assisted"

FORBIDDEN_PII_COLUMNS: frozenset[str] = frozenset(
    {
        "nama",
        "nama_pelapor",
        "nim",
        "nim_pelapor",
        "nomor_induk",
        "email",
        "email_pelapor",
        "whatsapp",
        "whatsapp_pelapor",
        "nomor_whatsapp",
        "no_hp",
        "telepon",
        "phone",
        "pelapor_id",
        "kode_akses",
        "kode_akses_hash",
        "ip_pengirim",
        "ip_pengirim_hash",
        "kata_sandi",
        "password",
    }
)

_TRUTHY_STRINGS = frozenset({"1", "true", "yes", "ya", "y", "verified"})
_FALSY_STRINGS = frozenset({"0", "false", "no", "tidak", "n", "unverified", ""})


class DatasetFormatError(ValueError):
    """Raised when an input dataset file violates schema, encoding, or privacy rules."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class DatasetRecord(BaseModel):
    """Strict input row schema for privacy-clean aspiration ML datasets (verified or synthetic MVP)."""

    model_config = ConfigDict(extra="forbid")

    id: Optional[str] = Field(default=None, max_length=64)
    judul: str = Field(default="")
    isi: str = Field(default="")
    kategori: Optional[str] = Field(default=None)
    urgensi: Optional[str] = Field(default=None)
    unit_tujuan: Optional[str] = Field(default=None)
    unit_status: Optional[str] = Field(default=None, max_length=32)
    alasan_unit: Optional[str] = Field(default=None, max_length=500)
    skenario: Optional[str] = Field(default=None, max_length=255)
    source_type: Optional[str] = Field(default=None, max_length=64)
    generation_id: Optional[str] = Field(default=None, max_length=64)
    is_verified: bool = Field(
        default=False,
        description="Wajib True agar baris dianggap ground truth terverifikasi untuk produksi",
    )
    group_id: Optional[str] = Field(
        default=None,
        max_length=128,
        description="Opsional pengelompokan anti-leakage (mis. ID aspirasi/pelapor/benang isu)",
    )
    source_ref: Optional[str] = Field(
        default=None,
        max_length=128,
        description="Referensi non-PII asal baris dataset untuk audit",
    )


def _coerce_bool(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)) and raw in (0, 1):
        return bool(raw)
    if isinstance(raw, str):
        cleaned = raw.strip().lower()
        if cleaned in _TRUTHY_STRINGS:
            return True
        if cleaned in _FALSY_STRINGS:
            return False
    raise DatasetFormatError(
        "INVALID_VERIFIED_FLAG",
        f"Nilai is_verified tidak valid: {raw!r} (gunakan boolean true/false).",
    )


def _clean_nullable_str(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    cleaned = str(raw).strip()
    return cleaned or None


def _check_headers_privacy_and_scope(columns: Iterable[str]) -> None:
    normalized = {str(col).strip().lower() for col in columns if col is not None}
    pii_hits = sorted(normalized & FORBIDDEN_PII_COLUMNS)
    if pii_hits:
        raise DatasetFormatError(
            "FORBIDDEN_PII_COLUMNS",
            f"Dataset mengandung kolom PII terlarang yang wajib dihapus sebelum eksperimen: {pii_hits}.",
        )
    if "judul" not in normalized or "isi" not in normalized:
        raise DatasetFormatError(
            "MISSING_REQUIRED_TEXT_COLUMNS",
            "Dataset wajib memiliki minimal kolom 'judul' dan 'isi'.",
        )


def load_dataset_records(file_path: Path) -> List[DatasetRecord]:
    """Load and validate dataset rows from CSV or JSONL with strict PII & schema enforcement."""
    resolved = Path(file_path)
    if not resolved.exists() or not resolved.is_file():
        raise DatasetFormatError(
            "DATASET_FILE_NOT_FOUND",
            f"File dataset tidak ditemukan: {resolved}",
        )

    suffix = resolved.suffix.lower()
    raw_rows: List[Dict[str, Any]] = []

    if suffix == ".csv":
        with resolved.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            if not reader.fieldnames:
                raise DatasetFormatError("EMPTY_DATASET_HEADER", "Header CSV dataset kosong.")
            _check_headers_privacy_and_scope(reader.fieldnames)
            for row in reader:
                normalized_row = {
                    (k.strip().lower() if isinstance(k, str) else ""): v
                    for k, v in row.items()
                    if k is not None
                }
                raw_rows.append(normalized_row)
    elif suffix == ".jsonl":
        with resolved.open("r", encoding="utf-8") as fh:
            for line_no, raw_line in enumerate(fh, start=1):
                stripped = raw_line.strip()
                if not stripped:
                    continue
                try:
                    parsed = json.loads(stripped)
                except json.JSONDecodeError as exc:
                    raise DatasetFormatError(
                        "INVALID_JSONL_SYNTAX",
                        f"Baris JSONL ke-{line_no} tidak valid.",
                    ) from exc
                if not isinstance(parsed, dict):
                    raise DatasetFormatError(
                        "INVALID_JSONL_ROW",
                        f"Baris JSONL ke-{line_no} harus berupa objek JSON.",
                    )
                normalized_row = {str(k).strip().lower(): v for k, v in parsed.items()}
                _check_headers_privacy_and_scope(normalized_row.keys())
                raw_rows.append(normalized_row)
    else:
        raise DatasetFormatError(
            "UNSUPPORTED_DATASET_FORMAT",
            f"Format dataset '{suffix}' tidak didukung; gunakan .csv atau .jsonl.",
        )

    records: List[DatasetRecord] = []
    for idx, row in enumerate(raw_rows, start=1):
        payload: Dict[str, Any] = dict(row)
        payload["id"] = _clean_nullable_str(payload.get("id"))
        payload["judul"] = str(payload.get("judul") or "").strip()
        payload["isi"] = str(payload.get("isi") or "").strip()
        payload["kategori"] = _clean_nullable_str(payload.get("kategori"))
        payload["urgensi"] = _clean_nullable_str(payload.get("urgensi"))
        payload["unit_tujuan"] = _clean_nullable_str(payload.get("unit_tujuan"))
        payload["unit_status"] = _clean_nullable_str(payload.get("unit_status"))
        payload["alasan_unit"] = _clean_nullable_str(payload.get("alasan_unit"))
        payload["skenario"] = _clean_nullable_str(payload.get("skenario"))
        payload["source_type"] = _clean_nullable_str(payload.get("source_type"))
        payload["generation_id"] = _clean_nullable_str(payload.get("generation_id"))
        payload["group_id"] = _clean_nullable_str(payload.get("group_id"))
        payload["source_ref"] = _clean_nullable_str(payload.get("source_ref"))
        if "is_verified" in payload:
            payload["is_verified"] = _coerce_bool(payload["is_verified"])
        else:
            payload["is_verified"] = False
        try:
            records.append(DatasetRecord.model_validate(payload))
        except ValidationError as exc:
            raise DatasetFormatError(
                "DATASET_SCHEMA_VALIDATION_ERROR",
                f"Validasi skema gagal pada baris ke-{idx}: {exc.errors()[0].get('msg')}",
            ) from exc

    return records


@dataclass(frozen=True)
class TargetAuditSummary:
    """Per-target label audit metrics including distribution, validity, and readiness checks."""

    target: TargetName
    valid_allowed_labels: Tuple[str, ...]
    labeled_verified_count: int
    missing_label_count: int
    invalid_label_count: int
    invalid_labels_found: Tuple[str, ...]
    conflicting_duplicate_groups: int
    unique_deduplicated_samples: int
    class_distribution: Dict[str, int]
    imbalance_ratio: Optional[float]
    is_ready: bool
    blocking_reasons: Tuple[str, ...]


@dataclass(frozen=True)
class DatasetAuditReport:
    """Comprehensive scientific audit of dataset format, labels, duplicates, PII, and readiness."""

    total_rows: int
    verified_rows: int
    unverified_rows: int
    synthetic_rows: int
    verified_real_rows: int
    unit_needs_review_rows: int
    empty_raw_text_rows: int
    empty_preprocessed_rows: int
    exact_duplicate_groups: int
    exact_duplicate_extra_rows: int
    preprocessed_duplicate_groups: int
    preprocessed_duplicate_extra_rows: int
    inline_pii_redactions: Dict[str, int]
    preprocessing_fingerprint: str
    targets: Dict[str, TargetAuditSummary]
    is_ready_for_any_target: bool
    blocking_reasons: Tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _canonical_lookup_map(valid_labels: Sequence[str]) -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    for label in valid_labels:
        cleaned = str(label).strip()
        if cleaned:
            mapping[cleaned.lower()] = cleaned
    return mapping


def _stable_group_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]


def _is_synthetic_row(rec: DatasetRecord) -> bool:
    return (rec.source_type or "").strip().lower() == SYNTHETIC_SOURCE_TYPE


def audit_dataset(
    records: Sequence[DatasetRecord],
    *,
    valid_categories: Sequence[str],
    valid_urgencies: Sequence[str] = CANONICAL_URGENCY_LABELS,
    valid_target_units: Sequence[str] = CANONICAL_TARGET_UNITS,
    preprocessor: Optional[IndonesianTextPreprocessor] = None,
    min_samples_per_class: int = 10,
    min_classes: int = 2,
    allow_unverified_synthetic: bool = False,
) -> DatasetAuditReport:
    """Audit dataset completeness, label validity, duplicates, leakage groups, PII, and readiness."""
    prep = preprocessor or IndonesianTextPreprocessor(PreprocessingConfig())
    cat_map = _canonical_lookup_map(valid_categories)
    urg_map = _canonical_lookup_map(valid_urgencies)
    unit_map = _canonical_lookup_map(valid_target_units)

    total_rows = len(records)
    verified_rows = 0
    unverified_rows = 0
    synthetic_rows = 0
    verified_real_rows = 0
    unit_needs_review_rows = 0
    empty_raw_text_rows = 0
    empty_preprocessed_rows = 0

    pii_totals = {
        "ums_emails": 0,
        "general_emails": 0,
        "urls": 0,
        "phones": 0,
        "nims": 0,
        "id_numbers": 0,
    }

    raw_text_counter: Counter[str] = Counter()
    pre_text_counter: Counter[str] = Counter()

    # Track eligible non-empty samples per target for audit
    per_target_rows: Dict[TargetName, List[Tuple[str, str, str]]] = {
        "kategori": [],
        "urgensi": [],
        "unit_tujuan": [],
    }
    missing_counts: Dict[TargetName, int] = {"kategori": 0, "urgensi": 0, "unit_tujuan": 0}
    invalid_counts: Dict[TargetName, int] = {"kategori": 0, "urgensi": 0, "unit_tujuan": 0}
    invalid_seen: Dict[TargetName, Set[str]] = {
        "kategori": set(),
        "urgensi": set(),
        "unit_tujuan": set(),
    }

    for rec in records:
        is_syn = _is_synthetic_row(rec)
        if is_syn:
            synthetic_rows += 1
        if (rec.unit_status or "").strip().lower() == "needs_review":
            unit_needs_review_rows += 1

        anon_j = anonymize_text(rec.judul)
        anon_i = anonymize_text(rec.isi)
        pii_totals["ums_emails"] += anon_j.ums_emails_redacted + anon_i.ums_emails_redacted
        pii_totals["general_emails"] += anon_j.general_emails_redacted + anon_i.general_emails_redacted
        pii_totals["urls"] += anon_j.urls_redacted + anon_i.urls_redacted
        pii_totals["phones"] += anon_j.phones_redacted + anon_i.phones_redacted
        pii_totals["nims"] += anon_j.nims_redacted + anon_i.nims_redacted
        pii_totals["id_numbers"] += anon_j.id_numbers_redacted + anon_i.id_numbers_redacted

        combined_raw = combine_aspiration_text(
            anon_j.text,
            anon_i.text,
            title_repeat=prep.config.title_repeat,
        )
        if rec.is_verified:
            verified_rows += 1
            if not is_syn:
                verified_real_rows += 1
        else:
            unverified_rows += 1

        if not combined_raw:
            empty_raw_text_rows += 1
            continue

        raw_key = combined_raw.lower()
        raw_text_counter[raw_key] += 1

        preprocessed = prep.preprocess_text(combined_raw)
        if not preprocessed:
            empty_preprocessed_rows += 1
            continue

        pre_text_counter[preprocessed] += 1

        if not rec.is_verified and not (allow_unverified_synthetic and is_syn):
            continue

        # Category label check (dynamically against active DB categories)
        if rec.kategori is None:
            missing_counts["kategori"] += 1
        else:
            canonical_cat = cat_map.get(rec.kategori.strip().lower())
            if canonical_cat is None:
                invalid_counts["kategori"] += 1
                invalid_seen["kategori"].add(rec.kategori.strip())
            else:
                per_target_rows["kategori"].append((raw_key, preprocessed, canonical_cat))

        # Urgency label check (against canonical UrgensiAspirasi)
        if rec.urgensi is None:
            missing_counts["urgensi"] += 1
        else:
            canonical_urg = urg_map.get(rec.urgensi.strip().lower())
            if canonical_urg is None:
                invalid_counts["urgensi"] += 1
                invalid_seen["urgensi"].add(rec.urgensi.strip())
            else:
                per_target_rows["urgensi"].append((raw_key, preprocessed, canonical_urg))

        # Target unit label check (against canonical 13 units / provided valid_target_units)
        if rec.unit_tujuan is None:
            missing_counts["unit_tujuan"] += 1
        else:
            canonical_unit = unit_map.get(rec.unit_tujuan.strip().lower())
            if canonical_unit is None:
                invalid_counts["unit_tujuan"] += 1
                invalid_seen["unit_tujuan"].add(rec.unit_tujuan.strip())
            else:
                per_target_rows["unit_tujuan"].append((raw_key, preprocessed, canonical_unit))

    exact_dup_groups = sum(1 for c in raw_text_counter.values() if c > 1)
    exact_dup_extra = sum(c - 1 for c in raw_text_counter.values() if c > 1)
    pre_dup_groups = sum(1 for c in pre_text_counter.values() if c > 1)
    pre_dup_extra = sum(c - 1 for c in pre_text_counter.values() if c > 1)

    target_summaries: Dict[str, TargetAuditSummary] = {}
    for target_name, allowed_map in (
        ("kategori", cat_map),
        ("urgensi", urg_map),
        ("unit_tujuan", unit_map),
    ):
        rows = per_target_rows[target_name]
        by_preprocessed: Dict[str, Set[str]] = defaultdict(set)
        dedup_pairs: Set[Tuple[str, str]] = set()
        for raw_key, pre_text, label in rows:
            _ = raw_key
            by_preprocessed[pre_text].add(label)
            dedup_pairs.add((pre_text, label))

        conflicting_groups = sum(1 for lbls in by_preprocessed.values() if len(lbls) > 1)
        clean_dedup = [
            (pre_text, label)
            for pre_text, label in dedup_pairs
            if len(by_preprocessed[pre_text]) == 1
        ]
        dist_counter = Counter(label for _, label in clean_dedup)
        class_distribution = dict(sorted(dist_counter.items()))

        imbalance_ratio: Optional[float] = None
        if len(dist_counter) >= 2:
            counts = list(dist_counter.values())
            imbalance_ratio = round(max(counts) / min(counts), 4)

        reasons: List[str] = []
        if not allowed_map:
            reasons.append(f"NO_ACTIVE_ALLOWED_LABELS:{target_name}")
        if len(clean_dedup) == 0:
            reasons.append(f"NO_VERIFIED_LABELED_DATA:{target_name}")
        if len(dist_counter) < min_classes:
            reasons.append(
                f"INSUFFICIENT_DISTINCT_CLASSES:{target_name}({len(dist_counter)}<{min_classes})"
            )
        undersized = sorted(
            f"{cls}={cnt}" for cls, cnt in dist_counter.items() if cnt < min_samples_per_class
        )
        if undersized:
            reasons.append(
                f"INSUFFICIENT_SAMPLES_PER_CLASS:{target_name}({','.join(undersized)}<{min_samples_per_class})"
            )
        if invalid_counts[target_name] > 0:
            reasons.append(f"INVALID_LABELS_PRESENT:{target_name}({invalid_counts[target_name]})")
        if conflicting_groups > 0:
            reasons.append(f"CONFLICTING_DUPLICATE_LABELS:{target_name}({conflicting_groups})")

        target_summaries[target_name] = TargetAuditSummary(
            target=target_name,
            valid_allowed_labels=tuple(sorted(allowed_map.values())),
            labeled_verified_count=len(rows),
            missing_label_count=missing_counts[target_name],
            invalid_label_count=invalid_counts[target_name],
            invalid_labels_found=tuple(sorted(invalid_seen[target_name])),
            conflicting_duplicate_groups=conflicting_groups,
            unique_deduplicated_samples=len(clean_dedup),
            class_distribution=class_distribution,
            imbalance_ratio=imbalance_ratio,
            is_ready=len(reasons) == 0,
            blocking_reasons=tuple(reasons),
        )

    global_blockers: List[str] = []
    if total_rows == 0:
        global_blockers.append("EMPTY_DATASET")
    if verified_rows == 0 and total_rows > 0:
        global_blockers.append("NO_HUMAN_VERIFIED_GROUND_TRUTH")

    is_ready_any = any(t.is_ready for t in target_summaries.values()) and (
        len(global_blockers) == 0
        or (
            allow_unverified_synthetic
            and synthetic_rows > 0
            and global_blockers == ["NO_HUMAN_VERIFIED_GROUND_TRUTH"]
        )
    )
    if not is_ready_any and not global_blockers:
        global_blockers.append("NO_TARGET_MEETS_TRAINING_READINESS_THRESHOLD")

    return DatasetAuditReport(
        total_rows=total_rows,
        verified_rows=verified_rows,
        unverified_rows=unverified_rows,
        synthetic_rows=synthetic_rows,
        verified_real_rows=verified_real_rows,
        unit_needs_review_rows=unit_needs_review_rows,
        empty_raw_text_rows=empty_raw_text_rows,
        empty_preprocessed_rows=empty_preprocessed_rows,
        exact_duplicate_groups=exact_dup_groups,
        exact_duplicate_extra_rows=exact_dup_extra,
        preprocessed_duplicate_groups=pre_dup_groups,
        preprocessed_duplicate_extra_rows=pre_dup_extra,
        inline_pii_redactions=pii_totals,
        preprocessing_fingerprint=prep.fingerprint,
        targets=target_summaries,
        is_ready_for_any_target=is_ready_any,
        blocking_reasons=tuple(global_blockers),
    )


@dataclass(frozen=True)
class PreparedSample:
    """Single anonymized, deduplicated sample ready for leakage-safe splitting."""

    anonymized_judul: str
    anonymized_isi: str
    preprocessed_text: str
    label: str
    leakage_group_id: str
    is_verified: bool = True
    source_type: Optional[str] = None
    source_ref: Optional[str] = None


@dataclass(frozen=True)
class PreparedTargetDataset:
    """Clean per-target dataset separated from raw input without data leakage."""

    target: TargetName
    preprocessing_config: PreprocessingConfig
    samples: Tuple[PreparedSample, ...]
    dropped_unverified: int
    dropped_empty: int
    dropped_invalid_label: int
    dropped_exact_duplicates: int
    dropped_conflicting_duplicates: int
    total_pii_redactions: int
    preprocessing_mode: PreprocessingMode = "sastrawi_v1"
    verified_sample_count: int = 0
    synthetic_unverified_sample_count: int = 0

    @property
    def contains_unverified_synthetic(self) -> bool:
        return self.synthetic_unverified_sample_count > 0

    @property
    def is_production_export_eligible(self) -> bool:
        return (
            len(self.samples) > 0
            and self.verified_sample_count == len(self.samples)
            and not self.contains_unverified_synthetic
        )

    @property
    def class_distribution(self) -> Dict[str, int]:
        return dict(sorted(Counter(s.label for s in self.samples).items()))


def _extract_target_label(rec: DatasetRecord, target: TargetName) -> Optional[str]:
    if target == "kategori":
        return rec.kategori
    if target == "urgensi":
        return rec.urgensi
    return rec.unit_tujuan


def prepare_target_dataset(
    records: Sequence[DatasetRecord],
    *,
    target: TargetName,
    valid_labels: Sequence[str],
    preprocessor: Optional[IndonesianTextPreprocessor] = None,
    preprocessing_mode: PreprocessingMode = "sastrawi_v1",
    allow_unverified_synthetic: bool = False,
) -> PreparedTargetDataset:
    """Anonymize, validate, deduplicate, and assign anti-leakage groups for one target.

    Preserves `is_verified=False` strictly: unverified synthetic rows are included ONLY
    when `allow_unverified_synthetic=True` AND `source_type == 'synthetic_llm_assisted'`,
    and are never promoted to production-export-eligible verified ground truth.
    """
    if preprocessing_mode == "experiment_raw":
        prep_config = (
            preprocessor.config
            if preprocessor is not None
            else PreprocessingConfig(
                version="experiment-tfidf-raw-v1",
                lowercase=True,
                strip_urls_and_emails=False,
                remove_digits=False,
                remove_stopwords=False,
                use_stemming=False,
                min_token_length=2,
                title_repeat=1,
            )
        )
        prep = None
    else:
        prep = preprocessor or IndonesianTextPreprocessor(PreprocessingConfig())
        prep_config = prep.config

    allowed_map = _canonical_lookup_map(valid_labels)

    dropped_unverified = 0
    dropped_empty = 0
    dropped_invalid_label = 0
    total_pii_redactions = 0

    candidates: List[PreparedSample] = []
    labels_by_preprocessed: Dict[str, Set[str]] = defaultdict(set)

    for rec in records:
        is_syn = _is_synthetic_row(rec)
        if not rec.is_verified and not (allow_unverified_synthetic and is_syn):
            dropped_unverified += 1
            continue

        raw_label = _extract_target_label(rec, target)
        if raw_label is None:
            dropped_invalid_label += 1
            continue
        canonical_label = allowed_map.get(raw_label.strip().lower())
        if canonical_label is None:
            dropped_invalid_label += 1
            continue

        anon_j = anonymize_text(rec.judul)
        anon_i = anonymize_text(rec.isi)
        total_pii_redactions += anon_j.total_redactions + anon_i.total_redactions

        if preprocessing_mode == "experiment_raw":
            preprocessed, _ = preprocess_raw_experiment_text(
                anon_j.text,
                anon_i.text,
                title_repeat=prep_config.title_repeat,
                anonymize_pii=False,
            )
        else:
            assert prep is not None
            preprocessed = prep.preprocess_aspiration(anon_j.text, anon_i.text)

        if not preprocessed:
            dropped_empty += 1
            continue

        # Group key prevents identical or explicitly linked aspirations from leaking across splits
        group_key = (
            rec.group_id.strip()
            if rec.group_id
            else f"txt:{_stable_group_hash(preprocessed.lower())}"
        )
        labels_by_preprocessed[preprocessed].add(canonical_label)
        candidates.append(
            PreparedSample(
                anonymized_judul=anon_j.text,
                anonymized_isi=anon_i.text,
                preprocessed_text=preprocessed,
                label=canonical_label,
                leakage_group_id=group_key,
                is_verified=bool(rec.is_verified),
                source_type=rec.source_type,
                source_ref=rec.source_ref or rec.id,
            )
        )

    seen_pre_label: Set[Tuple[str, str]] = set()
    clean_samples: List[PreparedSample] = []
    dropped_exact_duplicates = 0
    dropped_conflicting_duplicates = 0

    for sample in candidates:
        if len(labels_by_preprocessed[sample.preprocessed_text]) > 1:
            dropped_conflicting_duplicates += 1
            continue
        dedup_key = (sample.preprocessed_text, sample.label)
        if dedup_key in seen_pre_label:
            dropped_exact_duplicates += 1
            continue
        seen_pre_label.add(dedup_key)
        clean_samples.append(sample)

    verified_count = sum(1 for s in clean_samples if s.is_verified)
    synthetic_unverified_count = sum(1 for s in clean_samples if not s.is_verified)

    return PreparedTargetDataset(
        target=target,
        preprocessing_config=prep_config,
        samples=tuple(clean_samples),
        dropped_unverified=dropped_unverified,
        dropped_empty=dropped_empty,
        dropped_invalid_label=dropped_invalid_label,
        dropped_exact_duplicates=dropped_exact_duplicates,
        dropped_conflicting_duplicates=dropped_conflicting_duplicates,
        total_pii_redactions=total_pii_redactions,
        preprocessing_mode=preprocessing_mode,
        verified_sample_count=verified_count,
        synthetic_unverified_sample_count=synthetic_unverified_count,
    )
