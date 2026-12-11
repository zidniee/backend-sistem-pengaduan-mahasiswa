"""Unit tests for `app.modules.classification.ml` (loader, pipeline, predictor, regression)."""

import pytest
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.svm import LinearSVC

from app.modules.aspirations.models import UrgensiAspirasi
from app.modules.classification.ml.constants import (
    CANONICAL_CATEGORY_NAMES,
    CANONICAL_TARGET_UNIT_SET,
    CANONICAL_URGENCY_LABELS,
)
from app.modules.classification.ml.loader import ModelLoadState
from app.modules.classification.ml.pipeline import ModelRegistry
from app.modules.classification.ml.predictor import (
    extract_calibrated_probability,
    parse_canonical_urgency,
    predict_single_head,
)
from app.modules.classification.models import StatusInferensiML


@pytest.mark.unit
def test_predictor_regression_parity_against_pre_refactor_baseline() -> None:
    """Predictions and calibrated probabilities must remain identical after module restructuring."""
    registry = ModelRegistry()
    report = registry.load_from_settings()
    try:
        assert report.state == ModelLoadState.READY

        expected_cases = [
            (
                "AC ruang kuliah gedung J lantai 2 rusak",
                "Sudah 3 hari AC di ruang J.2.1 mati dan menetes air.",
                "Fasilitas & Infrastruktur Kampus",
                "Tinggi",
                "Direktorat Aset, Sarana, dan Prasarana",
                0.9855,
                0.5932,
                0.9625,
            ),
            (
                "Gangguan jaringan Wi-Fi dan portal MyKRS",
                "Sejak pagi Wi-Fi kampus putus dan KRS tidak bisa dibuka.",
                "Teknologi Informasi & Jaringan",
                "Tinggi",
                "Direktorat Sistem dan Teknologi Informasi",
                0.9676,
                0.5525,
                0.9182,
            ),
            (
                "Pengajuan keringanan dan cicilan UKT semester gasal",
                "Mohon informasi prosedur banding dan cicilan UKT mahasiswa.",
                "Keuangan & Biaya Pendidikan",
                "Rendah",
                "Direktorat Keuangan",
                0.9834,
                0.627,
                0.973,
            ),
        ]

        for judul, isi, exp_cat, exp_urg, exp_unit, p_cat, p_urg, p_unit in expected_cases:
            out = registry.predict(judul, isi)
            assert out.status_inferensi == StatusInferensiML.BERHASIL
            assert out.kategori_label == exp_cat
            assert out.kategori_label in CANONICAL_CATEGORY_NAMES
            assert out.urgensi is not None and out.urgensi.value == exp_urg
            assert out.urgensi.value in CANONICAL_URGENCY_LABELS
            assert out.unit_tujuan == exp_unit
            assert out.unit_tujuan in CANONICAL_TARGET_UNIT_SET
            assert out.prob_kategori == pytest.approx(p_cat, abs=1e-4)
            assert out.prob_urgensi == pytest.approx(p_urg, abs=1e-4)
            assert out.prob_unit_tujuan == pytest.approx(p_unit, abs=1e-4)
    finally:
        registry.unload()


@pytest.mark.unit
def test_predictor_helpers_never_fabricate_uncalibrated_probabilities() -> None:
    """Uncalibrated `LinearSVC` must return `None` probability (never converts `decision_function`)."""
    vec = TfidfVectorizer()
    X = vec.fit_transform(["lampu rusak gedung", "tagihan ukt biaya"])
    clf = LinearSVC(random_state=42).fit(X, ["Rendah", "Tinggi"])

    label, prob = predict_single_head(clf, vec.transform(["lampu gedung"]))
    assert label in {"Rendah", "Tinggi"}
    assert prob is None
    assert extract_calibrated_probability(clf, X[:1], "Rendah") is None
    assert parse_canonical_urgency("tinggi") == UrgensiAspirasi.TINGGI
    assert parse_canonical_urgency("tidak_valid") is None
