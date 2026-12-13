"""Deterministic Indonesian text preprocessing shared between offline training and online inference.

Single source of truth to prevent training-serving skew for the Linear SVM + TF-IDF pipeline.
Uses PySastrawi's bundled Indonesian dictionary and stopword list (100% offline, zero external
corpus download required at runtime). Never logs raw input aspiration text to protect reporter privacy.
"""

from dataclasses import asdict, dataclass
import hashlib
import json
import re
import threading
import unicodedata
from typing import Iterable, List, Optional, Sequence, Tuple

from Sastrawi.Stemmer.StemmerFactory import StemmerFactory
from Sastrawi.StopWordRemover.StopWordRemoverFactory import StopWordRemoverFactory

PREPROCESSING_PIPELINE_VERSION = "id-tfidf-svm-v1"

_URL_PATTERN = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_UMS_EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+\-]+@student\.ums\.ac\.id\b", re.IGNORECASE)
_EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
# Indonesian mobile / WhatsApp numbers: 08xx, +628xx, 628xx (with optional dashes/spaces)
_PHONE_ID_PATTERN = re.compile(r"(?<!\d)(?:\+?62|0)[\s\-]?8[1-9](?:[\s\-]?\d){7,11}(?!\d)")
# UMS student NIM format (e.g., L200230001, C100230042, A410220123)
_UMS_NIM_PATTERN = re.compile(r"\b[A-Za-z]{1,2}\d{8,10}\b")
# Indonesian NIK / long numeric IDs (12-18 digits)
_LONG_NUMERIC_ID_PATTERN = re.compile(r"\b\d{12,18}\b")
_NON_ALPHA_PATTERN = re.compile(r"[^a-z\s]+")
_NON_ALNUM_PATTERN = re.compile(r"[^a-z0-9\s]+")
_MULTISPACE_PATTERN = re.compile(r"\s+")


@dataclass(frozen=True)
class AnonymizationResult:
    """Sanitized text and non-sensitive counts of redacted inline PII entities."""

    text: str
    ums_emails_redacted: int = 0
    general_emails_redacted: int = 0
    urls_redacted: int = 0
    phones_redacted: int = 0
    nims_redacted: int = 0
    id_numbers_redacted: int = 0

    @property
    def total_redactions(self) -> int:
        return (
            self.ums_emails_redacted
            + self.general_emails_redacted
            + self.urls_redacted
            + self.phones_redacted
            + self.nims_redacted
            + self.id_numbers_redacted
        )


def anonymize_text(raw_text: Optional[str]) -> AnonymizationResult:
    """Scrub inline student PII (NIM, email, phone/WA, URL, long numeric IDs) in-memory before ML."""
    if not raw_text or not isinstance(raw_text, str):
        return AnonymizationResult(text="")

    text = raw_text
    text, ums_email_n = _UMS_EMAIL_PATTERN.subn(" ", text)
    text, gen_email_n = _EMAIL_PATTERN.subn(" ", text)
    text, url_n = _URL_PATTERN.subn(" ", text)
    text, phone_n = _PHONE_ID_PATTERN.subn(" ", text)
    text, nim_n = _UMS_NIM_PATTERN.subn(" ", text)
    text, id_num_n = _LONG_NUMERIC_ID_PATTERN.subn(" ", text)
    text = _MULTISPACE_PATTERN.sub(" ", text).strip()

    return AnonymizationResult(
        text=text,
        ums_emails_redacted=ums_email_n,
        general_emails_redacted=gen_email_n,
        urls_redacted=url_n,
        phones_redacted=phone_n,
        nims_redacted=nim_n,
        id_numbers_redacted=id_num_n,
    )


def preprocess_raw_experiment_text(
    judul: Optional[str],
    isi: Optional[str],
    *,
    title_repeat: int = 1,
    anonymize_pii: bool = True,
) -> Tuple[str, int]:
    """Prepare text for `experiment_raw` parity with inline PII anonymization before TF-IDF."""
    clean_judul = anonymize_text(judul).text if anonymize_pii else (judul or "").strip()
    clean_isi = anonymize_text(isi).text if anonymize_pii else (isi or "").strip()
    combined = combine_aspiration_text(clean_judul, clean_isi, title_repeat=title_repeat)
    normalized = _MULTISPACE_PATTERN.sub(" ", combined).strip()
    if not normalized:
        return "", 0
    tokens = [t for t in re.findall(r"\w+", normalized) if len(t) >= 1]
    if not tokens:
        return "", 0
    return normalized, len(tokens)

_STEMMER_LOCK = threading.Lock()
_SHARED_STEMMER = None
_SHARED_STOPWORDS: Optional[frozenset[str]] = None


def _get_shared_stemmer():
    """Lazily initialize and cache the PySastrawi Nazief-Adriani Indonesian stemmer."""
    global _SHARED_STEMMER
    if _SHARED_STEMMER is None:
        with _STEMMER_LOCK:
            if _SHARED_STEMMER is None:
                _SHARED_STEMMER = StemmerFactory().create_stemmer()
    return _SHARED_STEMMER


def _get_shared_stopwords() -> frozenset[str]:
    """Lazily initialize and cache the bundled PySastrawi Indonesian stopword set."""
    global _SHARED_STOPWORDS
    if _SHARED_STOPWORDS is None:
        with _STEMMER_LOCK:
            if _SHARED_STOPWORDS is None:
                words = StopWordRemoverFactory().get_stop_words()
                _SHARED_STOPWORDS = frozenset(w.strip().lower() for w in words if w and w.strip())
    return _SHARED_STOPWORDS


@dataclass(frozen=True)
class PreprocessingConfig:
    """Immutable preprocessing configuration recorded inside artifact manifests for parity checks."""

    version: str = PREPROCESSING_PIPELINE_VERSION
    lowercase: bool = True
    strip_urls_and_emails: bool = True
    remove_digits: bool = True
    remove_stopwords: bool = True
    use_stemming: bool = True
    min_token_length: int = 2
    title_repeat: int = 1

    def to_dict(self) -> dict:
        return asdict(self)

    def fingerprint(self) -> str:
        """Return deterministic SHA-256 hex digest of this preprocessing configuration."""
        canonical = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @classmethod
    def from_dict(cls, data: dict) -> "PreprocessingConfig":
        return cls(
            version=str(data.get("version", PREPROCESSING_PIPELINE_VERSION)),
            lowercase=bool(data.get("lowercase", True)),
            strip_urls_and_emails=bool(data.get("strip_urls_and_emails", True)),
            remove_digits=bool(data.get("remove_digits", True)),
            remove_stopwords=bool(data.get("remove_stopwords", True)),
            use_stemming=bool(data.get("use_stemming", True)),
            min_token_length=max(1, int(data.get("min_token_length", 2))),
            title_repeat=max(1, int(data.get("title_repeat", 1))),
        )


def combine_aspiration_text(
    judul: Optional[str],
    isi: Optional[str],
    *,
    title_repeat: int = 1,
) -> str:
    """Deterministically concatenate aspiration title and body before preprocessing."""
    parts: List[str] = []
    clean_judul = (judul or "").strip()
    clean_isi = (isi or "").strip()
    if clean_judul:
        repeat_count = max(1, int(title_repeat))
        parts.extend([clean_judul] * repeat_count)
    if clean_isi:
        parts.append(clean_isi)
    return " ".join(parts)


class IndonesianTextPreprocessor:
    """Deterministic Indonesian NLP preprocessor for Linear SVM + TF-IDF training & inference."""

    def __init__(
        self,
        config: Optional[PreprocessingConfig] = None,
        *,
        extra_stopwords: Optional[Iterable[str]] = None,
    ) -> None:
        self.config = config or PreprocessingConfig()
        self._extra_stopwords: frozenset[str] = (
            frozenset(w.strip().lower() for w in extra_stopwords if w and w.strip())
            if extra_stopwords
            else frozenset()
        )
        self._stem_cache: dict[str, str] = {}

    @property
    def fingerprint(self) -> str:
        return self.config.fingerprint()

    def _stopwords(self) -> frozenset[str]:
        if not self.config.remove_stopwords:
            return frozenset()
        base = _get_shared_stopwords()
        if not self._extra_stopwords:
            return base
        return base | self._extra_stopwords

    def _stem_token(self, token: str) -> str:
        cached = self._stem_cache.get(token)
        if cached is not None:
            return cached
        stemmed = str(_get_shared_stemmer().stem(token)).strip()
        # Bound cache memory safely during long-running service lifetime
        if len(self._stem_cache) < 50_000:
            self._stem_cache[token] = stemmed
        return stemmed

    def preprocess_text(self, raw_text: Optional[str]) -> str:
        """Transform raw Indonesian text into normalized, whitespace-separated tokens."""
        if not raw_text or not isinstance(raw_text, str):
            return ""

        text = unicodedata.normalize("NFKC", raw_text)
        if self.config.lowercase:
            text = text.lower()
        if self.config.strip_urls_and_emails:
            text = _URL_PATTERN.sub(" ", text)
            text = _EMAIL_PATTERN.sub(" ", text)

        if self.config.remove_digits:
            text = _NON_ALPHA_PATTERN.sub(" ", text)
        else:
            text = _NON_ALNUM_PATTERN.sub(" ", text)

        text = _MULTISPACE_PATTERN.sub(" ", text).strip()
        if not text:
            return ""

        tokens = text.split(" ")
        stopwords = self._stopwords()
        min_len = self.config.min_token_length
        use_stemming = self.config.use_stemming

        processed: List[str] = []
        for token in tokens:
            if len(token) < min_len:
                continue
            if stopwords and token in stopwords:
                continue
            final_token = self._stem_token(token) if use_stemming else token
            if not final_token or len(final_token) < min_len:
                continue
            if stopwords and final_token in stopwords:
                continue
            processed.append(final_token)

        return " ".join(processed)

    def preprocess_aspiration(self, judul: Optional[str], isi: Optional[str]) -> str:
        """Combine and preprocess an aspiration's title and body consistently."""
        combined = combine_aspiration_text(
            judul,
            isi,
            title_repeat=self.config.title_repeat,
        )
        return self.preprocess_text(combined)

    def preprocess_batch(self, texts: Sequence[Optional[str]]) -> List[str]:
        """Preprocess a sequence of documents deterministically (training & batch evaluation)."""
        return [self.preprocess_text(item) for item in texts]
