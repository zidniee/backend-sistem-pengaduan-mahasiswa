"""Phase 2.2.0 Wave 4.5.3 tests: Dataset schema/PII audit, leakage-safe splitting, Linear SVM experiments,
preprocessing evaluation, and controlled artifact export.

IMPORTANT:
- All text samples inside this test module are purely mechanical unit-test fixtures constructed
  solely to verify software correctness of the dataset/experiment harness; they are NEVER claimed
  as research data and NEVER exported to the operational `ml/` directory.
"""

import csv
import json
from pathlib import Path
from typing import List

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import Kategori
from app.modules.classification.ml.constants import (
    CANONICAL_TARGET_UNITS,
    CANONICAL_URGENCY_LABELS,
)
from app.modules.classification.ml.loader import ArtifactLoader, ModelLoadState
from app.modules.classification.experiments.dataset import (
    DatasetFormatError,
    DatasetRecord,
    anonymize_text,
    audit_dataset,
    load_dataset_records,
    prepare_target_dataset,
)
from app.modules.classification.experiments.evaluation import (
    run_reproducible_benchmark,
    save_evaluation_report,
)
from app.modules.classification.experiments.experiments import (
    ArtifactExportBlockedError,
    DEFAULT_EXPERIMENT_GRID,
    ExperimentCandidateConfig,
    ExperimentDataError,
    ModelEligibilityPolicy,
    evaluate_preprocessing_impact,
    export_verified_artifact_bundle,
    run_linear_svm_experiment,
    split_prepared_dataset,
)
from app.modules.classification.models import StatusInferensiML
from app.modules.classification.ml.pipeline import LinearSvmPipeline
from app.modules.classification.ml.preprocessing import (
    IndonesianTextPreprocessor,
    PreprocessingConfig,
)
from db_guard import TestDatabaseContext

_ACTIVE_CAT_1 = "Uji Kategori Fasilitas W453"
_ACTIVE_CAT_2 = "Uji Kategori Akademik W453"
_INACTIVE_CAT = "Uji Kategori Nonaktif W453"


def _build_mechanical_fixture_records(
    cat_1: str = _ACTIVE_CAT_1,
    cat_2: str = _ACTIVE_CAT_2,
    *,
    n_cat_1: int = 36,
    n_cat_2: int = 24,
) -> List[DatasetRecord]:
    """Purely mechanical separable fixtures for harness verification (NOT research data)."""
    facility_terms = [
        "lampu", "proyektor", "kursi", "meja", "listrik", "koridor",
        "gedung", "ventilasi", "kipas", "papan", "pintu", "toilet",
    ]
    academic_terms = [
        "nilai", "transkrip", "jadwal", "skripsi", "dosen", "praktikum",
        "portal", "ujian", "presensi", "krs", "sia", "matakuliah",
    ]
    wing_tokens = ["utara", "selatan", "timur", "barat", "tengah", "pojok"]
    time_tokens = ["pagi", "siang", "sore", "malam", "senin", "selasa", "rabu", "kamis"]
    records: List[DatasetRecord] = []
    for idx in range(n_cat_1):
        t1 = facility_terms[idx % len(facility_terms)]
        t2 = facility_terms[(idx // len(facility_terms) + 1) % len(facility_terms)]
        t3 = wing_tokens[idx % len(wing_tokens)]
        t4 = time_tokens[(idx // 6) % len(time_tokens)]
        # Introduce intentional class imbalance on urgency (`Tinggi` vs `Sedang`)
        urg = "Tinggi" if idx < int(n_cat_1 * 0.75) else "Sedang"
        urg_cue = "darurat mendesak bahaya" if urg == "Tinggi" else "rutin berkala ringan"
        records.append(
            DatasetRecord(
                judul=f"Kerusakan {t1} ruang kuliah sisi {t3} waktu {t4}",
                isi=(
                    f"Kondisi {t1} dan {t2} pada ruang kuliah gedung sisi {t3} bersifat {urg_cue} "
                    f"pada jam {t4} sehingga aktivitas belajar terhambat."
                ),
                kategori=cat_1,
                urgensi=urg,
                unit_tujuan=CANONICAL_TARGET_UNITS[1],
                is_verified=True,
                group_id=f"grp-f-{idx}",
                source_ref=f"fixture-f-{idx}",
            )
        )
    for idx in range(n_cat_2):
        t1 = academic_terms[idx % len(academic_terms)]
        t2 = academic_terms[(idx // len(academic_terms) + 1) % len(academic_terms)]
        t3 = wing_tokens[idx % len(wing_tokens)]
        t4 = time_tokens[(idx // 4) % len(time_tokens)]
        urg = "Sedang" if idx < int(n_cat_2 * 0.75) else "Tinggi"
        urg_cue = "darurat mendesak bahaya" if urg == "Tinggi" else "rutin berkala ringan"
        records.append(
            DatasetRecord(
                judul=f"Kendala {t1} sistem akademik bagian {t3} hari {t4}",
                isi=(
                    f"Sinkronisasi {t1} serta {t2} mahasiswa pada layanan kampus bagian {t3} "
                    f"bersifat {urg_cue} sejak hari {t4} sesuai jadwal perkuliahan."
                ),
                kategori=cat_2,
                urgensi=urg,
                unit_tujuan=CANONICAL_TARGET_UNITS[0],
                is_verified=True,
                group_id=f"grp-a-{idx}",
                source_ref=f"fixture-a-{idx}",
            )
        )
    return records


# ===========================================================================
# 1. Dataset Format, Forbidden PII/O-02 Columns, Anonymization & Verified Gate
# ===========================================================================


@pytest.mark.unit
def test_wave453_dataset_format_pii_rejection_anonymization_and_verified_gating(
    tmp_path: Path,
) -> None:
    """CSV/JSONL loader rejects forbidden PII/O-02 columns, scrubs inline PII, and gates unverified rows."""
    # 1a. Reject raw PII column in CSV
    bad_pii_csv = tmp_path / "bad_pii.csv"
    with bad_pii_csv.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["judul", "isi", "email_pelapor", "kategori"])
        writer.writeheader()
        writer.writerow(
            {
                "judul": "Judul uji",
                "isi": "Isi uji",
                "email_pelapor": "l200230001@student.ums.ac.id",
                "kategori": _ACTIVE_CAT_1,
            }
        )
    with pytest.raises(DatasetFormatError) as exc_pii:
        load_dataset_records(bad_pii_csv)
    assert exc_pii.value.code == "FORBIDDEN_PII_COLUMNS"

    # 1b. Accept `unit_tujuan` column (O-02 DECIDED) and validate against CANONICAL_TARGET_UNITS
    valid_3target_jsonl = tmp_path / "valid_3target.jsonl"
    valid_3target_jsonl.write_text(
        json.dumps(
            {
                "judul": "Judul uji 3 target",
                "isi": "Isi uji fasilitas gedung kuliah",
                "kategori": _ACTIVE_CAT_1,
                "urgensi": "Tinggi",
                "unit_tujuan": CANONICAL_TARGET_UNITS[0],
                "source_type": "synthetic_llm_assisted",
                "is_verified": False,
            }
        )
        + "\n"
        + json.dumps(
            {
                "judul": "Unit tujuan tidak kanonik",
                "isi": "Isi uji unit tujuan invalid",
                "kategori": _ACTIVE_CAT_2,
                "urgensi": "Sedang",
                "unit_tujuan": "Unit Fiktif Tidak Terdaftar",
                "source_type": "synthetic_llm_assisted",
                "is_verified": False,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    loaded_3target = load_dataset_records(valid_3target_jsonl)
    assert len(loaded_3target) == 2
    assert loaded_3target[0].unit_tujuan == CANONICAL_TARGET_UNITS[0]
    assert loaded_3target[0].is_verified is False

    # Default audit/prepare keeps is_verified=False excluded
    default_audit = audit_dataset(
        loaded_3target,
        valid_categories=[_ACTIVE_CAT_1, _ACTIVE_CAT_2],
        valid_target_units=CANONICAL_TARGET_UNITS,
        min_samples_per_class=1,
    )
    assert default_audit.verified_rows == 0
    assert default_audit.synthetic_rows == 2
    assert default_audit.targets["unit_tujuan"].labeled_verified_count == 0
    assert "NO_HUMAN_VERIFIED_GROUND_TRUTH" in default_audit.blocking_reasons

    default_prep_unit = prepare_target_dataset(
        loaded_3target,
        target="unit_tujuan",
        valid_labels=CANONICAL_TARGET_UNITS,
    )
    assert len(default_prep_unit.samples) == 0
    assert default_prep_unit.dropped_unverified == 2

    # Explicit MVP synthetic opt-in includes synthetic rows while preserving is_verified=False and validating canonical units
    mvp_audit = audit_dataset(
        loaded_3target,
        valid_categories=[_ACTIVE_CAT_1, _ACTIVE_CAT_2],
        valid_target_units=CANONICAL_TARGET_UNITS,
        min_samples_per_class=1,
        allow_unverified_synthetic=True,
    )
    assert mvp_audit.targets["unit_tujuan"].labeled_verified_count == 1
    assert mvp_audit.targets["unit_tujuan"].invalid_label_count == 1
    assert mvp_audit.targets["unit_tujuan"].invalid_labels_found == ("Unit Fiktif Tidak Terdaftar",)

    mvp_prep_unit = prepare_target_dataset(
        loaded_3target,
        target="unit_tujuan",
        valid_labels=CANONICAL_TARGET_UNITS,
        allow_unverified_synthetic=True,
    )
    assert len(mvp_prep_unit.samples) == 1
    assert mvp_prep_unit.samples[0].is_verified is False
    assert mvp_prep_unit.contains_unverified_synthetic is True
    assert mvp_prep_unit.is_production_export_eligible is False

    # 1c. Reject unsupported file extension & missing text columns
    bad_ext = tmp_path / "data.txt"
    bad_ext.write_text("hello", encoding="utf-8")
    with pytest.raises(DatasetFormatError) as exc_ext:
        load_dataset_records(bad_ext)
    assert exc_ext.value.code == "UNSUPPORTED_DATASET_FORMAT"

    # 1d. Valid CSV + JSONL ingestion + inline PII anonymization + unverified row gating
    valid_csv = tmp_path / "clean.csv"
    with valid_csv.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=["judul", "isi", "kategori", "urgensi", "is_verified", "group_id"],
        )
        writer.writeheader()
        writer.writerow(
            {
                "judul": "Lampu koridor rusak hub L200230099",
                "isi": (
                    "Mohon dicek email l200230099@student.ums.ac.id atau WA 0812-3456-7890 "
                    "dan https://example.ums.ac.id/foto lampu padam."
                ),
                "kategori": _ACTIVE_CAT_1,
                "urgensi": "Tinggi",
                "is_verified": "true",
                "group_id": "g-1",
            }
        )
        writer.writerow(
            {
                "judul": "Draft belum diverifikasi koordinator",
                "isi": "Data mentah yang labelnya belum diverifikasi tidak boleh menjadi ground truth.",
                "kategori": _ACTIVE_CAT_2,
                "urgensi": "Rendah",
                "is_verified": "false",
                "group_id": "g-2",
            }
        )

    loaded = load_dataset_records(valid_csv)
    assert len(loaded) == 2
    assert loaded[0].is_verified is True
    assert loaded[1].is_verified is False

    anon = anonymize_text(
        "NIM C100230042 email c100230042@student.ums.ac.id kontak +62 812-9999-0001 https://ums.ac.id/a"
    )
    assert anon.nims_redacted == 1
    assert anon.ums_emails_redacted == 1
    assert anon.phones_redacted == 1
    assert anon.urls_redacted == 1
    for secret in ("C100230042", "student.ums.ac.id", "812", "ums.ac.id"):
        assert secret not in anon.text

    prepared = prepare_target_dataset(
        loaded,
        target="kategori",
        valid_labels=[_ACTIVE_CAT_1, _ACTIVE_CAT_2],
    )
    assert len(prepared.samples) == 1
    assert prepared.dropped_unverified == 1
    assert prepared.total_pii_redactions >= 4
    assert "l200230099" not in prepared.samples[0].preprocessed_text
    assert "0812" not in prepared.samples[0].anonymized_isi


# ===========================================================================
# 2. Dynamic Label Validation Against Active Master Categories in Isolated DB
# ===========================================================================


@pytest.mark.integration
def test_wave453_label_validation_against_active_master_categories_and_urgencies(
    isolated_test_db: TestDatabaseContext,
    seeded_test_db: None,
) -> None:
    """Category validation must resolve dynamically against active DB `kategori` (rejecting inactive/unknown)."""
    _ = seeded_test_db

    async def _seed_and_fetch_active_categories(session: AsyncSession) -> List[str]:
        async with session.begin():
            session.add_all(
                [
                    Kategori(nama=_ACTIVE_CAT_1, is_active=True),
                    Kategori(nama=_ACTIVE_CAT_2, is_active=True),
                    Kategori(nama=_INACTIVE_CAT, is_active=False),
                ]
            )
            await session.flush()
            rows = (
                await session.execute(
                    select(Kategori.nama)
                    .where(Kategori.is_active.is_(True), Kategori.deleted_at.is_(None))
                    .order_by(Kategori.id)
                )
            ).scalars().all()
            return list(rows)

    async def _cleanup(session: AsyncSession) -> None:
        async with session.begin():
            await session.execute(
                delete(Kategori).where(
                    Kategori.nama.in_([_ACTIVE_CAT_1, _ACTIVE_CAT_2, _INACTIVE_CAT])
                )
            )

    try:
        active_names = isolated_test_db.run_sync(_seed_and_fetch_active_categories)
        assert _ACTIVE_CAT_1 in active_names
        assert _ACTIVE_CAT_2 in active_names
        assert _INACTIVE_CAT not in active_names

        records = [
            DatasetRecord(
                judul="Lampu koridor rusak",
                isi="Lampu padam di gedung perkuliahan lantai dua.",
                kategori=_ACTIVE_CAT_1,
                urgensi="Tinggi",
                is_verified=True,
            ),
            DatasetRecord(
                judul="Kategori nonaktif tidak sah",
                isi="Label yang menunjuk kategori nonaktif wajib ditolak audit.",
                kategori=_INACTIVE_CAT,
                urgensi="Sedang",
                is_verified=True,
            ),
            DatasetRecord(
                judul="Kategori karangan tidak ada di master",
                isi="Label karangan dan urgensi tidak kanonik wajib ditolak audit.",
                kategori="Kategori Karangan Liar",
                urgensi="Darurat Maksimal",
                is_verified=True,
            ),
        ]
        report = audit_dataset(
            records,
            valid_categories=active_names,
            valid_urgencies=CANONICAL_URGENCY_LABELS,
            min_samples_per_class=1,
        )
        kat_audit = report.targets["kategori"]
        urg_audit = report.targets["urgensi"]

        assert kat_audit.labeled_verified_count == 1
        assert kat_audit.invalid_label_count == 2
        assert set(kat_audit.invalid_labels_found) == {_INACTIVE_CAT, "Kategori Karangan Liar"}
        assert kat_audit.is_ready is False
        assert any("INVALID_LABELS_PRESENT" in r for r in kat_audit.blocking_reasons)

        assert urg_audit.invalid_label_count == 1
        assert urg_audit.invalid_labels_found == ("Darurat Maksimal",)
        assert urg_audit.is_ready is False

        # Empty corpus audit must honestly report NOT ready (reflecting O-01 OPEN state)
        empty_report = audit_dataset([], valid_categories=active_names)
        assert empty_report.total_rows == 0
        assert empty_report.is_ready_for_any_target is False
        assert "EMPTY_DATASET" in empty_report.blocking_reasons
    finally:
        isolated_test_db.run_sync(_cleanup)


# ===========================================================================
# 3. Duplicate, Empty, Conflicting Label Detection & Anti-Leakage Group Split
# ===========================================================================


@pytest.mark.unit
def test_wave453_duplicate_empty_conflict_detection_and_leakage_safe_group_splitting() -> None:
    """Audit detects empty/duplicate/conflicting rows and group split guarantees zero leakage."""
    records = [
        # Empty raw text
        DatasetRecord(judul="   ", isi="", kategori=_ACTIVE_CAT_1, urgensi="Tinggi", is_verified=True),
        # Empty after preprocessing (only stopwords/numbers/punctuation)
        DatasetRecord(
            judul="12345 !!!",
            isi="yang di ke dari dan atau pada",
            kategori=_ACTIVE_CAT_1,
            urgensi="Tinggi",
            is_verified=True,
        ),
        # Exact duplicates (same label -> deduplicated)
        DatasetRecord(
            judul="Proyektor ruang kuliah rusak",
            isi="Proyektor lantai dua gedung padam total.",
            kategori=_ACTIVE_CAT_1,
            urgensi="Tinggi",
            is_verified=True,
        ),
        DatasetRecord(
            judul="Proyektor ruang kuliah rusak",
            isi="Proyektor lantai dua gedung padam total.",
            kategori=_ACTIVE_CAT_1,
            urgensi="Tinggi",
            is_verified=True,
        ),
        # Post-preprocessing near-duplicate with CONFLICTING label -> must be flagged & excluded!
        DatasetRecord(
            judul="Nilai portal SIA terlambat",
            isi="Nilai praktikum mahasiswa belum muncul di portal SIA.",
            kategori=_ACTIVE_CAT_2,
            urgensi="Sedang",
            is_verified=True,
        ),
        DatasetRecord(
            judul="NILAI portal SIA terlambat!!! 2026",
            isi="Nilai praktikum mahasiswa yang belum muncul di portal SIA.",
            kategori=_ACTIVE_CAT_1,  # Conflicting label!
            urgensi="Sedang",
            is_verified=True,
        ),
    ]

    report = audit_dataset(
        records,
        valid_categories=[_ACTIVE_CAT_1, _ACTIVE_CAT_2],
        min_samples_per_class=1,
    )
    assert report.empty_raw_text_rows == 1
    assert report.empty_preprocessed_rows == 1
    assert report.exact_duplicate_groups == 1
    assert report.exact_duplicate_extra_rows == 1
    assert report.preprocessed_duplicate_groups == 2
    assert report.targets["kategori"].conflicting_duplicate_groups == 1
    assert any("CONFLICTING_DUPLICATE_LABELS" in r for r in report.targets["kategori"].blocking_reasons)

    prepared = prepare_target_dataset(
        records,
        target="kategori",
        valid_labels=[_ACTIVE_CAT_1, _ACTIVE_CAT_2],
    )
    assert prepared.dropped_empty == 2
    assert prepared.dropped_exact_duplicates == 1
    assert prepared.dropped_conflicting_duplicates == 2
    assert len(prepared.samples) == 1  # Only the clean deduplicated facility row remains!

    # Now verify anti-leakage group splitting when multiple distinct texts share explicit `group_id`
    grouped_records: List[DatasetRecord] = []
    base = _build_mechanical_fixture_records(n_cat_1=16, n_cat_2=16)
    for idx, rec in enumerate(base):
        # Assign pairs of records to the same group_id (2 records per group)
        grouped_records.append(rec.model_copy(update={"group_id": f"shared-group-{rec.kategori}-{idx // 2}"}))

    prep_grouped = prepare_target_dataset(
        grouped_records,
        target="kategori",
        valid_labels=[_ACTIVE_CAT_1, _ACTIVE_CAT_2],
    )
    train_s, test_s, strategy = split_prepared_dataset(prep_grouped, test_size=0.25, random_state=42)
    assert "stratified_group_kfold" in strategy
    train_groups = {s.leakage_group_id for s in train_s}
    test_groups = {s.leakage_group_id for s in test_s}
    assert train_groups.isdisjoint(test_groups)
    assert len(train_s) + len(test_s) == len(prep_grouped.samples)


# ===========================================================================
# 4 & 5. Reproducibility, Comprehensive Metrics, Class Imbalance & Eligibility Gate
# ===========================================================================


@pytest.mark.unit
def test_wave453_experiment_reproducibility_metrics_imbalance_and_eligibility_gate() -> None:
    """Linear SVM experiment is deterministic, compares configs on one split, and enforces eligibility."""
    ml_snapshot_before = sorted(
        p.relative_to(settings.ML_ARTIFACTS_DIR).as_posix()
        for p in settings.ML_ARTIFACTS_DIR.rglob("*")
    )
    records = _build_mechanical_fixture_records(n_cat_1=36, n_cat_2=24)
    prep_cat = prepare_target_dataset(
        records,
        target="kategori",
        valid_labels=[_ACTIVE_CAT_1, _ACTIVE_CAT_2],
    )

    rep_run1 = run_linear_svm_experiment(
        prep_cat,
        candidates=DEFAULT_EXPERIMENT_GRID,
        test_size=0.25,
        random_state=42,
    )
    rep_run2 = run_linear_svm_experiment(
        prep_cat,
        candidates=DEFAULT_EXPERIMENT_GRID,
        test_size=0.25,
        random_state=42,
    )

    # Exact reproducibility across repeated runs
    assert rep_run1.to_dict() == rep_run2.to_dict()
    assert rep_run1.group_overlap_count == 0
    assert rep_run1.train_count + rep_run1.test_count == len(prep_cat.samples)
    assert len(rep_run1.candidates) == len(DEFAULT_EXPERIMENT_GRID)

    # Verify rich metrics beyond accuracy (macro/weighted P/R/F1, confusion matrix, per-class report)
    best = rep_run1.best_result
    assert 0.0 <= best.accuracy <= 1.0
    assert 0.0 <= best.macro_precision <= 1.0
    assert 0.0 <= best.macro_recall <= 1.0
    assert 0.0 <= best.macro_f1 <= 1.0
    assert 0.0 <= best.weighted_f1 <= 1.0
    assert best.macro_f1 >= 0.90
    assert best.beats_majority_baseline is True
    assert sum(sum(row) for row in best.confusion_matrix) == rep_run1.test_count
    for lbl in best.labels:
        assert lbl in best.classification_report
        assert {"precision", "recall", "f1-score", "support"}.issubset(
            best.classification_report[lbl].keys()
        )
    assert rep_run1.eligibility.is_eligible is True
    assert rep_run1.eligibility.blocking_reasons == ()

    # Verify eligibility gate blocks undersized dataset even if mechanical F1 is high
    small_records = _build_mechanical_fixture_records(n_cat_1=6, n_cat_2=6)
    prep_small = prepare_target_dataset(
        small_records,
        target="kategori",
        valid_labels=[_ACTIVE_CAT_1, _ACTIVE_CAT_2],
    )
    small_report = run_linear_svm_experiment(
        prep_small,
        candidates=(DEFAULT_EXPERIMENT_GRID[0],),
        test_size=0.25,
        random_state=42,
        eligibility_policy=ModelEligibilityPolicy(
            min_total_samples=60,
            min_samples_per_class=10,
            min_test_samples_per_class=2,
            min_macro_f1=0.70,
        ),
    )
    assert small_report.eligibility.is_eligible is False
    assert any("TOTAL_SAMPLES_BELOW_MIN" in r for r in small_report.eligibility.blocking_reasons)
    assert any("MIN_CLASS_SAMPLES_BELOW_MIN" in r for r in small_report.eligibility.blocking_reasons)

    # Verify tiny dataset (<4 samples) refuses cleanly instead of producing bogus metrics
    tiny_prep = prepare_target_dataset(
        records[:2],
        target="kategori",
        valid_labels=[_ACTIVE_CAT_1, _ACTIVE_CAT_2],
    )
    with pytest.raises(ExperimentDataError):
        run_linear_svm_experiment(tiny_prep)


# ===========================================================================
# 6. Production Preprocessing Parity & PySastrawi Impact Analysis
# ===========================================================================


@pytest.mark.unit
def test_wave453_preprocessing_parity_and_pysastrawi_impact_analysis() -> None:
    """Dataset preparation matches production `IndonesianTextPreprocessor` and diagnoses PySastrawi collisions."""
    prod_config = PreprocessingConfig()
    prod_prep = IndonesianTextPreprocessor(prod_config)

    sample_rec = DatasetRecord(
        judul="Perbaikan penerangan koridor dan AC ruang kuliah",
        isi="Mohon perbaikan fasilitas listrik, wifi, KRS, dan layanan SIA kampus UMS.",
        kategori=_ACTIVE_CAT_1,
        urgensi="Tinggi",
        is_verified=True,
    )
    prepared = prepare_target_dataset(
        [sample_rec],
        target="kategori",
        valid_labels=[_ACTIVE_CAT_1],
        preprocessor=prod_prep,
    )
    assert prepared.preprocessing_config.fingerprint() == prod_config.fingerprint()
    assert prepared.samples[0].preprocessed_text == prod_prep.preprocess_aspiration(
        sample_rec.judul,
        sample_rec.isi,
    )

    impact = evaluate_preprocessing_impact(
        [
            "Perbaikan penerangan koridor gedung kuliah dan kebersihan ruangan.",
            "Permohonan keringanan UKT, kendala KRS, dan gangguan portal SIA.",
        ],
        config=prod_config,
    )
    assert impact.preprocessing_fingerprint == prod_config.fingerprint()
    assert impact.documents_analyzed == 2
    assert impact.empty_after_preprocessing == 0
    assert impact.removed_post_stem_stopwords >= 1

    # Confirms exact known PySastrawi collision: `perbaikan` -> `baik` (removed as stopword)
    collision_pairs = {(c.original_token, c.stemmed_token) for c in impact.stem_stopword_collisions}
    assert ("perbaikan", "baik") in collision_pairs

    campus_map = {item.term: item for item in impact.campus_domain_audit}
    assert campus_map["ukt"].retained is True
    assert campus_map["krs"].retained is True
    assert campus_map["sia"].retained is True
    assert campus_map["ac"].retained is True
    assert campus_map["wifi"].retained is True
    assert campus_map["perbaikan"].retained is False
    assert campus_map["perbaikan"].reason == "dropped_post_stem_stopword:baik"


# ===========================================================================
# 7. Controlled Artifact Export, Manifest Verification & Production Lock
# ===========================================================================


@pytest.mark.unit
def test_wave453_controlled_artifact_export_manifest_and_production_lock(
    tmp_path: Path,
) -> None:
    """Export enforces eligibility & production `ml/` lock, produces valid manifest/SHA-256, and matches pipeline."""
    ml_snapshot_before = sorted(
        p.relative_to(settings.ML_ARTIFACTS_DIR).as_posix()
        for p in settings.ML_ARTIFACTS_DIR.rglob("*")
    )
    records = _build_mechanical_fixture_records(n_cat_1=36, n_cat_2=24)
    prep_cat = prepare_target_dataset(
        records,
        target="kategori",
        valid_labels=[_ACTIVE_CAT_1, _ACTIVE_CAT_2],
    )
    prep_urg = prepare_target_dataset(
        records,
        target="urgensi",
        valid_labels=CANONICAL_URGENCY_LABELS,
    )
    prep_unit = prepare_target_dataset(
        records,
        target="unit_tujuan",
        valid_labels=CANONICAL_TARGET_UNITS,
    )

    cat_report = run_linear_svm_experiment(prep_cat, test_size=0.25, random_state=42)
    urg_report = run_linear_svm_experiment(prep_urg, test_size=0.25, random_state=42)
    unit_report = run_linear_svm_experiment(prep_unit, test_size=0.25, random_state=42)
    assert cat_report.eligibility.is_eligible is True
    assert urg_report.eligibility.is_eligible is True
    assert unit_report.eligibility.is_eligible is True

    # 1. Production `ml/` directory is strictly LOCKED unless `allow_production_export=True`
    with pytest.raises(ArtifactExportBlockedError) as exc_prod_lock:
        export_verified_artifact_bundle(
            settings.ML_ARTIFACTS_DIR,
            model_version="blocked-prod-v1",
            category_dataset=prep_cat,
            category_report=cat_report,
            priority_dataset=prep_urg,
            priority_report=urg_report,
            target_unit_dataset=prep_unit,
            target_unit_report=unit_report,
        )
    assert exc_prod_lock.value.code == "PRODUCTION_EXPORT_LOCKED"

    # 1b. Unverified synthetic dataset is strictly BLOCKED from production export even if allow_production_export=True
    syn_records = [
        rec.model_copy(update={"is_verified": False, "source_type": "synthetic_llm_assisted"})
        for rec in records
    ]
    prep_syn_cat = prepare_target_dataset(
        syn_records,
        target="kategori",
        valid_labels=[_ACTIVE_CAT_1, _ACTIVE_CAT_2],
        allow_unverified_synthetic=True,
    )
    assert prep_syn_cat.contains_unverified_synthetic is True
    assert prep_syn_cat.is_production_export_eligible is False
    syn_cat_report = run_linear_svm_experiment(prep_syn_cat, test_size=0.25, random_state=42)
    with pytest.raises(ArtifactExportBlockedError) as exc_syn_export:
        export_verified_artifact_bundle(
            settings.ML_ARTIFACTS_DIR,
            model_version="blocked-syn-v1",
            category_dataset=prep_syn_cat,
            category_report=syn_cat_report,
            allow_production_export=True,
        )
    assert exc_syn_export.value.code == "UNVERIFIED_DATASET_EXPORT_BLOCKED"

    # 2. Ineligible report is strictly BLOCKED from exporting
    strict_ineligible = run_linear_svm_experiment(
        prep_cat,
        candidates=(DEFAULT_EXPERIMENT_GRID[0],),
        test_size=0.25,
        random_state=42,
        eligibility_policy=ModelEligibilityPolicy(min_total_samples=500),
    )
    assert strict_ineligible.eligibility.is_eligible is False
    with pytest.raises(ArtifactExportBlockedError) as exc_inelig:
        export_verified_artifact_bundle(
            tmp_path / "blocked_ineligible",
            model_version="blocked-inelig-v1",
            category_dataset=prep_cat,
            category_report=strict_ineligible,
        )
    assert exc_inelig.value.code == "MODEL_NOT_ELIGIBLE_FOR_EXPORT"

    # 3. Export 3 verified targets to isolated `tmp_path` succeeds & passes ArtifactLoader + LinearSvmPipeline
    out_dir = tmp_path / "verified_bundle"
    load_report = export_verified_artifact_bundle(
        out_dir,
        model_version="harness-test-v1.0",
        category_dataset=prep_cat,
        category_report=cat_report,
        priority_dataset=prep_urg,
        priority_report=urg_report,
        target_unit_dataset=prep_unit,
        target_unit_report=unit_report,
    )
    assert load_report.state == ModelLoadState.READY
    assert load_report.manifest_present is True
    assert load_report.vectorizer_loaded is True
    assert load_report.bundle is not None
    assert load_report.bundle.target_unit_model is not None

    manifest_raw = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest_raw["confidence_score_enabled"] is False
    assert manifest_raw["targets"]["unit_tujuan"]["enabled"] is True
    assert manifest_raw["preprocessing"]["config_fingerprint"] == PreprocessingConfig().fingerprint()
    assert len(manifest_raw["vectorizer"]["sha256"]) == 64

    # Verify runtime `LinearSvmPipeline` produces 3 discrete predictions cleanly without confidence score
    pipe = LinearSvmPipeline(load_report.bundle)
    out = pipe.predict(
        "Kerusakan lampu dan proyektor ruang kuliah gedung",
        "Listrik ruang kuliah dan proyektor padam sehingga mengganggu belajar.",
    )
    assert out.status_inferensi == StatusInferensiML.BERHASIL
    assert out.kategori_label == _ACTIVE_CAT_1
    assert out.urgensi is not None
    assert out.unit_tujuan in CANONICAL_TARGET_UNITS
    assert not hasattr(out, "confidence")

    # Confirm operational `ml/` directory remains untouched by test exports!
    assert settings.ML_ARTIFACTS_DIR.exists()
    ml_snapshot_after = sorted(
        p.relative_to(settings.ML_ARTIFACTS_DIR).as_posix()
        for p in settings.ML_ARTIFACTS_DIR.rglob("*")
    )
    assert ml_snapshot_after == ml_snapshot_before


@pytest.mark.unit
def test_wave453_reproducible_three_target_benchmark_compares_raw_and_sastrawi(
    tmp_path: Path,
) -> None:
    """Out-of-sample 3-target benchmark is deterministic, compares raw vs PySastrawi, and keeps is_verified=False."""
    base_records = _build_mechanical_fixture_records(n_cat_1=18, n_cat_2=18)
    syn_records = [
        rec.model_copy(
            update={
                "is_verified": False,
                "source_type": "synthetic_llm_assisted",
            }
        )
        for rec in base_records
    ]

    rep1 = run_reproducible_benchmark(
        syn_records,
        test_size=0.25,
        n_splits=3,
        random_state=42,
        min_df=1,
        use_calibrated_cv=True,
        valid_categories=[_ACTIVE_CAT_1, _ACTIVE_CAT_2],
        valid_urgencies=["Tinggi", "Sedang"],
        valid_target_units=[CANONICAL_TARGET_UNITS[0], CANONICAL_TARGET_UNITS[1]],
        allow_unverified_synthetic=True,
    )
    rep2 = run_reproducible_benchmark(
        syn_records,
        test_size=0.25,
        n_splits=3,
        random_state=42,
        min_df=1,
        use_calibrated_cv=True,
        valid_categories=[_ACTIVE_CAT_1, _ACTIVE_CAT_2],
        valid_urgencies=["Tinggi", "Sedang"],
        valid_target_units=[CANONICAL_TARGET_UNITS[0], CANONICAL_TARGET_UNITS[1]],
        allow_unverified_synthetic=True,
    )

    # Strip timestamp for deterministic structural comparison
    rep1_cmp = {k: v for k, v in rep1.items() if k != "generated_at_utc"}
    rep2_cmp = {k: v for k, v in rep2.items() if k != "generated_at_utc"}
    assert rep1_cmp == rep2_cmp
    assert rep1["dataset_governance"]["verified_rows"] == 0
    assert rep1["dataset_governance"]["synthetic_rows"] == len(syn_records)
    assert rep1["dataset_governance"]["is_verified_preserved_false"] is True

    for target_name in ("kategori", "urgensi", "unit_tujuan"):
        for mode_name in ("experiment_raw", "sastrawi_v1"):
            entry = rep1["targets"][target_name][mode_name]
            holdout = entry["holdout"]
            cv = entry["cross_validation"]
            assert 0.0 <= holdout["accuracy"] <= 1.0
            assert 0.0 <= holdout["macro_precision"] <= 1.0
            assert 0.0 <= holdout["macro_recall"] <= 1.0
            assert 0.0 <= holdout["macro_f1"] <= 1.0
            assert 0.0 <= holdout["weighted_f1"] <= 1.0
            assert sum(sum(row) for row in holdout["confusion_matrix"]) == holdout["test_count"]
            for lbl in holdout["labels"]:
                assert lbl in holdout["classification_report"]
            assert cv["n_splits"] >= 2
            assert len(cv["fold_accuracies"]) == cv["n_splits"]

    saved_path = save_evaluation_report(rep1, tmp_path / "eval_report.json")
    assert saved_path.is_file()
    loaded = json.loads(saved_path.read_text(encoding="utf-8"))
    assert set(loaded["targets"].keys()) == {"kategori", "urgensi", "unit_tujuan"}
