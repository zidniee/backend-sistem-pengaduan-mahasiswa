"""Safe binary attachment validation (size, extension whitelist, magic bytes, private UUID storage)."""

from dataclasses import dataclass
import math
from pathlib import Path
import re
import uuid

from fastapi import UploadFile, status

from app.core.config import settings
from app.core.exceptions import FileUploadException

_EXTENSION_TO_MIME: dict[str, str] = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "pdf": "application/pdf",
}

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._\-\s]")


@dataclass(frozen=True)
class PreparedAttachment:
    """Validated binary attachment ready to be written privately outside webroot."""

    original_filename: str
    storage_key: str
    mime_type: str
    ukuran_kb: int
    content: bytes


def _detect_magic_mime(header: bytes) -> str | None:
    """Identify actual binary file type strictly from leading magic bytes."""
    if len(header) >= 3 and header[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if len(header) >= 8 and header[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "image/webp"
    if len(header) >= 5 and header[:5] == b"%PDF-":
        return "application/pdf"
    return None


def _sanitize_display_filename(raw_name: str) -> str:
    base_name = Path(raw_name or "lampiran").name.strip()
    cleaned = _SAFE_FILENAME_RE.sub("_", base_name)[:200].strip(" ._")
    return cleaned or "lampiran"


async def validate_upload_attachment(upload: UploadFile) -> PreparedAttachment:
    """Validate uploaded attachment size (<= 5MB), extension whitelist, and binary magic bytes."""
    raw_name = (upload.filename or "").strip()
    ext = Path(raw_name).suffix.lower().lstrip(".")
    allowed_exts = {e.lower().lstrip(".") for e in settings.ALLOWED_EXTENSIONS}
    if not ext or ext not in allowed_exts or ext not in _EXTENSION_TO_MIME:
        raise FileUploadException(
            message="Format berkas lampiran tidak didukung. Gunakan JPG, JPEG, PNG, WEBP, atau PDF.",
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            code="UNSUPPORTED_MEDIA_TYPE",
        )

    max_bytes = int(settings.MAX_UPLOAD_SIZE_MB) * 1024 * 1024
    # Read up to max_bytes + 1 to detect oversize safely without buffering unbounded files
    data = await upload.read(max_bytes + 1)
    if not data:
        raise FileUploadException(
            message="Berkas lampiran tidak boleh kosong.",
            status_code=status.HTTP_400_BAD_REQUEST,
            code="FILE_UPLOAD_ERROR",
        )
    if len(data) > max_bytes:
        raise FileUploadException(
            message=f"Ukuran berkas lampiran melebihi batas maksimal {settings.MAX_UPLOAD_SIZE_MB} MB.",
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            code="PAYLOAD_TOO_LARGE",
        )

    detected_mime = _detect_magic_mime(data[:16])
    expected_mime = _EXTENSION_TO_MIME[ext]
    if detected_mime is None or detected_mime != expected_mime:
        raise FileUploadException(
            message="Isi berkas lampiran tidak sesuai dengan ekstensi yang diizinkan (magic bytes tidak valid).",
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            code="UNSUPPORTED_MEDIA_TYPE",
        )

    storage_key = f"aspirations/{uuid.uuid4().hex}.{ext}"
    ukuran_kb = max(1, math.ceil(len(data) / 1024))
    return PreparedAttachment(
        original_filename=_sanitize_display_filename(raw_name),
        storage_key=storage_key,
        mime_type=detected_mime,
        ukuran_kb=ukuran_kb,
        content=data,
    )


def write_private_attachment(prepared: PreparedAttachment) -> Path:
    """Persist validated attachment to private UPLOAD_DIR outside webroot using random UUID key."""
    base_dir = settings.UPLOAD_DIR.resolve()
    target_path = (base_dir / prepared.storage_key).resolve()
    if base_dir not in target_path.parents:
        raise FileUploadException(
            message="Lokasi penyimpanan berkas tidak valid.",
            status_code=status.HTTP_400_BAD_REQUEST,
            code="FILE_UPLOAD_ERROR",
        )
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_bytes(prepared.content)
    return target_path


def cleanup_private_attachment(path: Path | None) -> None:
    """Best-effort cleanup of newly written attachment if DB transaction rolls back."""
    if path is not None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
