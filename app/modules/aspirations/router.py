from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Path as PathParam, Query, Request, status
from pydantic import ValidationError
from starlette.datastructures import UploadFile as StarletteUploadFile

from app.core.captcha import CaptchaVerifier, get_captcha_verifier
from app.core.config import settings
from app.core.exceptions import BadRequestException, ValidationException
from app.core.rate_limiter import extract_client_ip, rate_limit
from app.core.response import ApiErrorResponse
from app.models.dependencies import DatabaseSession
from app.modules.aspirations.attachments import PreparedAttachment, validate_upload_attachment
from app.modules.aspirations.schemas import (
    CategoryListResponse,
    MyAspirationDetailResponse,
    MyAspirationListResponse,
    PublicAspirationCreateRequest,
    PublicAspirationCreateResponse,
    PublicFeedListResponse,
    PublicStatisticsResponse,
    PublicSurveyCreateRequest,
    PublicSurveyResponse,
    PublicTrackRequest,
    PublicTrackResponse,
    TargetUnitListResponse,
    TargetUnitResponse,
)
from app.modules.aspirations.service import AspirationService, CategoryService
from app.modules.auth.cookies import require_csrf
from app.modules.auth.dependencies import CurrentUser, OptionalCurrentUser
from app.modules.classification.ml.constants import CANONICAL_TARGET_UNITS

meta_router = APIRouter(prefix="/meta", tags=["Metadata"])
public_router = APIRouter(prefix="/public/aspirations", tags=["Public Aspirations"])
my_router = APIRouter(prefix="/my/aspirations", tags=["My Aspirations"])
router = APIRouter()

_BOOLEAN_TRUE = {"1", "true", "yes", "on"}
_BOOLEAN_FALSE = {"0", "false", "no", "off"}
_OPTIONAL_INT_FIELDS = {"lokasi_id", "fakultas_id", "program_studi_id"}


def _format_pydantic_validation_error(exc: ValidationError) -> ValidationException:
    details = []
    for err in exc.errors():
        loc = [str(x) for x in err.get("loc", [])]
        details.append(
            {
                "field": ".".join(loc) if loc else "general",
                "message": err.get("msg", "Input tidak valid"),
                "type": err.get("type", "value_error"),
            }
        )
    return ValidationException(
        message="Validasi data input gagal.",
        code="VALIDATION_ERROR",
        details=details,
    )


async def _parse_submit_request(
    request: Request,
) -> tuple[PublicAspirationCreateRequest, Optional[PreparedAttachment]]:
    """Support both application/json and multipart/form-data (with optional binary attachment)."""
    content_type = (request.headers.get("content-type") or "").lower()
    prepared_attachment: Optional[PreparedAttachment] = None

    if content_type.startswith("multipart/form-data"):
        form = await request.form()
        raw_data: Dict[str, Any] = {}
        for key, value in form.multi_items():
            if key == "attachment":
                if isinstance(value, StarletteUploadFile) and (value.filename or "").strip():
                    prepared_attachment = await validate_upload_attachment(value)
                continue
            if isinstance(value, StarletteUploadFile):
                raise BadRequestException(
                    message=f"Field file '{key}' tidak dikenali. Gunakan field 'attachment'.",
                    code="BAD_REQUEST",
                )
            text_val = value.strip() if isinstance(value, str) else value
            if key == "is_anonymous" and isinstance(text_val, str):
                lowered = text_val.lower()
                if lowered in _BOOLEAN_TRUE:
                    raw_data[key] = True
                elif lowered in _BOOLEAN_FALSE:
                    raw_data[key] = False
                else:
                    raw_data[key] = text_val
            elif key in _OPTIONAL_INT_FIELDS and text_val == "":
                raw_data[key] = None
            elif key == "tanggal_kejadian" and text_val == "":
                raw_data[key] = None
            else:
                raw_data[key] = text_val
    else:
        try:
            body = await request.json()
        except Exception as exc:
            raise BadRequestException(
                message="Body permintaan harus berupa JSON atau multipart/form-data yang valid.",
                code="BAD_REQUEST",
            ) from exc
        if not isinstance(body, dict):
            raise BadRequestException(
                message="Payload JSON pengajuan aspirasi harus berupa objek.",
                code="BAD_REQUEST",
            )
        raw_data = body

    try:
        parsed_payload = PublicAspirationCreateRequest.model_validate(raw_data)
    except ValidationError as exc:
        raise _format_pydantic_validation_error(exc) from exc

    return parsed_payload, prepared_attachment


@meta_router.get(
    "/categories",
    response_model=CategoryListResponse,
    status_code=status.HTTP_200_OK,
    summary="Ambil daftar kategori aspirasi aktif",
    description=(
        "Mengambil seluruh master kategori aspirasi yang aktif (`is_active=True`) "
        "dan belum dihapus (`deleted_at IS NULL`) dari basis data MySQL secara terurut berdasarkan ID."
    ),
    responses={
        status.HTTP_429_TOO_MANY_REQUESTS: {
            "model": ApiErrorResponse,
            "description": "Batas permintaan global terlampaui.",
        },
        status.HTTP_500_INTERNAL_SERVER_ERROR: {
            "model": ApiErrorResponse,
            "description": "Kesalahan transaksi basis data atau server internal.",
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ApiErrorResponse,
            "description": "Layanan rate limiter sementara tidak tersedia (fail-closed).",
        },
    },
)
async def list_categories(db: DatabaseSession) -> CategoryListResponse:
    """Return all active, non-deleted aspiration categories from MySQL."""
    return await CategoryService.list_active_categories(db)


@meta_router.get(
    "/target-units",
    response_model=TargetUnitListResponse,
    status_code=status.HTTP_200_OK,
    summary="Ambil daftar 13 unit tujuan kanonik",
    description=(
        "Mengambil daftar 13 unit tujuan resmi UMS yang selaras dengan model klasifikasi "
        "Linear SVM + TF-IDF untuk referensi tampilan dan koreksi HITL."
    ),
    responses={
        status.HTTP_429_TOO_MANY_REQUESTS: {"model": ApiErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ApiErrorResponse},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ApiErrorResponse},
    },
)
async def list_target_units() -> TargetUnitListResponse:
    """Return canonical 13 target units aligned with the ML model."""
    return TargetUnitListResponse(
        target_units=[TargetUnitResponse(nama=name) for name in CANONICAL_TARGET_UNITS]
    )


@public_router.post(
    "",
    response_model=PublicAspirationCreateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Ajukan aspirasi mahasiswa (3 mode identitas)",
    description=(
        "Menerima pengajuan aspirasi publik maupun terautentikasi (Anonim, Non-Anonim Tanpa Login, "
        "atau Non-Anonim Dengan Login) dalam format `application/json` atau `multipart/form-data`. "
        "Menjalankan verifikasi CAPTCHA server-side, rate limit, menyimpan aspirasi atomik dengan "
        "`kategori_id = NULL` dan `is_publik = false`, serta menerbitkan kode akses rahasia 1x "
        "khusus pengiriman tanpa login."
    ),
    dependencies=[
        Depends(rate_limit(lambda: settings.RATE_LIMIT_PUBLIC_SUBMIT, "public_submit")),
        Depends(require_csrf),
    ],
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": ApiErrorResponse},
        status.HTTP_401_UNAUTHORIZED: {"model": ApiErrorResponse},
        status.HTTP_403_FORBIDDEN: {"model": ApiErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ApiErrorResponse},
        status.HTTP_413_CONTENT_TOO_LARGE: {"model": ApiErrorResponse},
        status.HTTP_415_UNSUPPORTED_MEDIA_TYPE: {"model": ApiErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ApiErrorResponse},
        status.HTTP_429_TOO_MANY_REQUESTS: {"model": ApiErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ApiErrorResponse},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ApiErrorResponse},
    },
)
async def submit_public_aspiration(
    request: Request,
    db: DatabaseSession,
    current_user: OptionalCurrentUser,
    captcha_verifier: CaptchaVerifier = Depends(get_captcha_verifier),
) -> PublicAspirationCreateResponse:
    """Submit a new student aspiration supporting all 3 decided identity models."""
    payload, prepared_attachment = await _parse_submit_request(request)
    return await AspirationService.submit_aspiration(
        db,
        payload=payload,
        captcha_verifier=captcha_verifier,
        current_user=current_user,
        client_ip=extract_client_ip(request),
        prepared_attachment=prepared_attachment,
    )


@public_router.post(
    "/track",
    response_model=PublicTrackResponse,
    status_code=status.HTTP_200_OK,
    summary="Lacak aspirasi tanpa login dengan Nomor Tiket & Kode Akses (2 Faktor)",
    description=(
        "Memverifikasi pasangan `kode_pelacakan` dan `kode_akses` rahasia melalui body JSON "
        "(tidak pernah lewat URL) secara constant-time terhadap hash HMAC-SHA256, menegakkan "
        "masa berlaku `selesai_pada + 30 hari`, serta mengembalikan linimasa publik tersanitasi "
        "tanpa data pribadi maupun kode akses."
    ),
    dependencies=[
        Depends(rate_limit(lambda: settings.RATE_LIMIT_PUBLIC_TRACK, "public_track")),
    ],
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ApiErrorResponse},
        status.HTTP_410_GONE: {"model": ApiErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ApiErrorResponse},
        status.HTTP_429_TOO_MANY_REQUESTS: {"model": ApiErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ApiErrorResponse},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ApiErrorResponse},
    },
)
async def track_public_aspiration(
    payload: PublicTrackRequest,
    db: DatabaseSession,
) -> PublicTrackResponse:
    """Track a non-login aspiration using 2-factor ticket code and secret access code."""
    return await AspirationService.track_by_ticket_and_code(db, payload)


@public_router.get(
    "/statistics",
    response_model=PublicStatisticsResponse,
    status_code=status.HTTP_200_OK,
    summary="Ambil statistik agregat transparansi publik aspirasi",
    description=(
        "Mengembalikan ringkasan KPI, distribusi kategori/status/gedung, tren bulanan UTC, serta "
        "agregat survei kepuasan tanpa PII, kontak, teks mentah `lokasi_lainnya`, ataupun informasi rahasia."
    ),
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": ApiErrorResponse},
        status.HTTP_429_TOO_MANY_REQUESTS: {"model": ApiErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ApiErrorResponse},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ApiErrorResponse},
    },
)
async def get_public_aspiration_statistics(
    db: DatabaseSession,
    period: Optional[str] = Query(
        default="all",
        description="Filter periode UTC: 'all' (default), 'YYYY', atau 'YYYY-MM'.",
    ),
) -> PublicStatisticsResponse:
    """Return strictly aggregate, PII-free public transparency statistics."""
    return await AspirationService.get_public_statistics(db, period=period)


@public_router.post(
    "/{ticketCode}/survey",
    response_model=PublicSurveyResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Kirim survei kepuasan pasca-penyelesaian aspirasi",
    description=(
        "Mencatat survei kepuasan bintang 1-5 dan ulasan opsional maksimal 1x setelah aspirasi berstatus `Selesai`. "
        "Verifikasi kepemilikan dilakukan via sesi akun pelapor atau kombinasi Nomor Tiket + Kode Akses Rahasia "
        "dalam jendela 30 hari pasca-penyelesaian."
    ),
    dependencies=[
        Depends(rate_limit(lambda: settings.RATE_LIMIT_PUBLIC_TRACK, "public_survey")),
        Depends(require_csrf),
    ],
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": ApiErrorResponse},
        status.HTTP_401_UNAUTHORIZED: {"model": ApiErrorResponse},
        status.HTTP_403_FORBIDDEN: {"model": ApiErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ApiErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ApiErrorResponse},
        status.HTTP_410_GONE: {"model": ApiErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ApiErrorResponse},
        status.HTTP_429_TOO_MANY_REQUESTS: {"model": ApiErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ApiErrorResponse},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ApiErrorResponse},
    },
)
async def submit_public_aspiration_survey(
    payload: PublicSurveyCreateRequest,
    db: DatabaseSession,
    current_user: OptionalCurrentUser,
    ticket_code: str = PathParam(..., alias="ticketCode", min_length=4, max_length=30),
) -> PublicSurveyResponse:
    """Submit one satisfaction survey for a completed aspiration (owner session or 2FA code)."""
    return await AspirationService.submit_public_survey(
        db,
        ticket_code=ticket_code,
        payload=payload,
        current_user=current_user,
    )


@public_router.get(
    "",
    response_model=PublicFeedListResponse,
    status_code=status.HTTP_200_OK,
    summary="Daftar publikasi aduan disetujui (is_publik=true)",
    description=(
        "Menampilkan daftar terpaginasi aspirasi yang secara eksplisit disetujui untuk publikasi "
        "(`is_publik=true`), berfokus pada workflow tracking tindakan Komisi I (`tampil_publik=true`), "
        "tanpa identitas pelapor, kontak, maupun kode akses."
    ),
    responses={
        status.HTTP_429_TOO_MANY_REQUESTS: {"model": ApiErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ApiErrorResponse},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ApiErrorResponse},
    },
)
async def list_published_public_aspirations(
    db: DatabaseSession,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=50),
) -> PublicFeedListResponse:
    """List strictly published public aspirations with sanitized Commission I timeline."""
    return await AspirationService.list_public_published(db, page=page, limit=limit)


@my_router.get(
    "",
    response_model=MyAspirationListResponse,
    status_code=status.HTTP_200_OK,
    summary="Daftar riwayat aspirasi permanen milik akun yang sedang login",
    description=(
        "Mengambil seluruh riwayat aspirasi milik pengguna terautentikasi (`pelapor_id == user.id`), "
        "termasuk kiriman anonim saat login, tanpa batas kedaluwarsa 30 hari."
    ),
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ApiErrorResponse},
        status.HTTP_403_FORBIDDEN: {"model": ApiErrorResponse},
        status.HTTP_429_TOO_MANY_REQUESTS: {"model": ApiErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ApiErrorResponse},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ApiErrorResponse},
    },
)
async def list_my_aspirations(
    current_user: CurrentUser,
    db: DatabaseSession,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=50),
) -> MyAspirationListResponse:
    """Return paginated permanent aspiration history for the logged-in user."""
    return await AspirationService.list_my_aspirations(
        db,
        current_user=current_user,
        page=page,
        limit=limit,
    )


@my_router.get(
    "/{aspiration_id}",
    response_model=MyAspirationDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Detail aspirasi milik akun yang sedang login",
    description=(
        "Mengambil detail lengkap aspirasi milik pengguna terautentikasi beserta linimasa publik "
        "(`tampil_publik=true`). Mengembalikan 404 apabila bukan milik pengguna yang login."
    ),
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ApiErrorResponse},
        status.HTTP_403_FORBIDDEN: {"model": ApiErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ApiErrorResponse},
        status.HTTP_429_TOO_MANY_REQUESTS: {"model": ApiErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ApiErrorResponse},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ApiErrorResponse},
    },
)
async def get_my_aspiration_detail(
    current_user: CurrentUser,
    db: DatabaseSession,
    aspiration_id: int = PathParam(..., ge=1),
) -> MyAspirationDetailResponse:
    """Return single aspiration detail strictly owned by the authenticated user."""
    return await AspirationService.get_my_aspiration_detail(
        db,
        current_user=current_user,
        aspiration_id=aspiration_id,
    )


router.include_router(meta_router)
router.include_router(public_router)
router.include_router(my_router)
