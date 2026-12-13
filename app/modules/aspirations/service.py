from datetime import date, datetime, timedelta, timezone
import hashlib
import math
import re
import secrets
from typing import List, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.captcha import CaptchaVerifier
from app.core.config import settings
from app.core.exceptions import (
    ConflictException,
    GoneException,
    NotFoundException,
    RateLimitExceededException,
    UnauthorizedException,
    ValidationException,
)
from app.core.logging import get_logger
from app.core.rate_limiter import default_rate_limiter, parse_rate_limit
from app.core.response import build_pagination_meta
from app.core.security import (
    generate_access_code,
    hash_access_code,
    hash_client_ip,
    verify_access_code,
)
from app.modules.aspirations.attachments import (
    PreparedAttachment,
    cleanup_private_attachment,
    write_private_attachment,
)
from app.modules.aspirations.models import (
    Aspirasi,
    Lampiran,
    ModeIdentitas,
    StatusAspirasi,
    StatusVerifikasi,
    TipeLampiran,
    UrgensiAspirasi,
)
from app.modules.aspirations.privacy import (
    can_submit_survey,
    is_access_code_expired,
    map_public_status_and_progress,
)
from app.modules.rbac.constants import MVP_OPERATIONAL_COMMISSION_LABEL
from app.modules.aspirations.repository import (
    AspirationRepository,
    CategoryRepository,
    MasterLookupRepository,
)
from app.core.exceptions import BadRequestException, ForbiddenException
from app.core.period import (
    build_utc_month_window,
    format_month_label_id,
    parse_utc_period,
)
from app.modules.aspirations.schemas import (
    CategoryListResponse,
    CategoryResponse,
    MyAspirationDetailResponse,
    MyAspirationListResponse,
    MyAspirationSummaryResponse,
    PublicAspirationCreateRequest,
    PublicAspirationCreateResponse,
    PublicCategoryStatItem,
    PublicFeedItemResponse,
    PublicFeedListResponse,
    PublicLocationStatItem,
    PublicMonthlyTrendItem,
    PublicStatisticsResponse,
    PublicStatisticsSummary,
    PublicStatusStatItem,
    PublicSurveyCreateRequest,
    PublicSurveyResponse,
    PublicTimelineItemResponse,
    PublicTrackItemResponse,
    PublicTrackRequest,
    PublicTrackResponse,
)
from app.modules.users.models import Pengguna
from app.modules.workflow.models import RiwayatStatus

logger = get_logger(__name__)

_NIM_PATTERN = re.compile(r"^[A-Za-z0-9._\-]{3,30}$")
_UMS_STUDENT_EMAIL_PATTERN = re.compile(r"^([a-z0-9._\-]{3,30})@student\.ums\.ac\.id$")
_WHATSAPP_PATTERN = re.compile(r"^[0-9+\-\s()]{8,30}$")
_TICKET_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_MAX_TICKET_GENERATION_ATTEMPTS = 5
_WIB_TZ = timezone(timedelta(hours=7))

_KODE_AKSES_NOTICE = (
    "Simpan nomor tiket dan kode akses rahasia ini. Kode akses hanya ditampilkan satu kali "
    "dan berlaku hingga 30 hari setelah aspirasi selesai."
)
_VALID_PUBLIC_FEED_STATUSES: dict[str, str] = {
    "menunggu verifikasi": "Menunggu Verifikasi",
    "diverifikasi": "Diverifikasi",
    "dalam penanganan": "Dalam Penanganan",
    "menunggu tindak lanjut": "Menunggu Tindak Lanjut",
    "selesai": "Selesai",
    "ditolak": "Ditolak",
}
_INITIAL_TIMELINE_NOTE = (
    "Aspirasi berhasil diterima dan masuk ke antrean verifikasi Komisi I DPM UMS."
)


class CategoryService:
    """Business service for public aspiration metadata queries."""

    @staticmethod
    async def list_active_categories(session: AsyncSession) -> CategoryListResponse:
        """Fetch active non-deleted categories from MySQL and map to response schema."""
        records = await CategoryRepository.list_active(session)
        return CategoryListResponse(
            categories=[CategoryResponse.model_validate(record) for record in records]
        )


def validate_student_email(raw_email: str) -> tuple[str, str]:
    """Validate `<nim>@student.ums.ac.id` format and return `(normalized_email, email_nim_local)`."""
    normalized = raw_email.strip().lower()
    match = _UMS_STUDENT_EMAIL_PATTERN.match(normalized)
    if not match:
        raise ValidationException(
            message="Email mahasiswa harus menggunakan format resmi nim@student.ums.ac.id.",
            code="INVALID_STUDENT_EMAIL",
        )
    return normalized, match.group(1)


def validate_whatsapp(raw_wa: str) -> str:
    cleaned = raw_wa.strip()
    digits = "".join(ch for ch in cleaned if ch.isdigit())
    if not _WHATSAPP_PATTERN.match(cleaned) or len(digits) < 8:
        raise ValidationException(
            message="Nomor WhatsApp tidak valid (minimal 8 digit, 8-30 karakter).",
            code="VALIDATION_ERROR",
        )
    return cleaned


def validate_nim(raw_nim: str) -> str:
    cleaned = raw_nim.strip()
    if not _NIM_PATTERN.match(cleaned):
        raise ValidationException(
            message="Format NIM mahasiswa tidak valid (3-30 karakter alfanumerik).",
            code="VALIDATION_ERROR",
        )
    return cleaned


def validate_incident_date(tanggal_kejadian: Optional[date]) -> None:
    if tanggal_kejadian is not None:
        today_wib = datetime.now(_WIB_TZ).date()
        if tanggal_kejadian > today_wib:
            raise ValidationException(
                message="Tanggal kejadian tidak boleh melebihi tanggal hari ini.",
                code="VALIDATION_ERROR",
            )


_validate_student_email = validate_student_email
_validate_whatsapp = validate_whatsapp
_validate_nim = validate_nim


def _build_public_timeline(aspiration: Aspirasi) -> List[PublicTimelineItemResponse]:
    """Return strictly `tampil_publik=True` and non-deleted timeline rows ordered chronologically."""
    rows = [
        row
        for row in (aspiration.riwayat_status or [])
        if row.tampil_publik and row.deleted_at is None
    ]
    rows.sort(key=lambda r: (r.created_at, r.id))
    return [
        PublicTimelineItemResponse(
            id=row.id,
            status=row.status.value,
            status_verifikasi=row.status_verifikasi,
            aksi_label=row.aksi_label,
            catatan_publik=row.catatan_publik,
            created_at=row.created_at,
        )
        for row in rows
    ]


def _ticket_rate_limit_bucket(kode_pelacakan: str) -> str:
    digest = hashlib.sha256(kode_pelacakan.strip().upper().encode("utf-8")).hexdigest()[:32]
    return f"public_track_ticket:{digest}"


class AspirationService:
    """Core business service for aspiration submission, 2FA tracking, public feed, and account history."""

    @staticmethod
    def generate_ticket_code(*, year: Optional[int] = None) -> str:
        """Generate a unique, concurrency-safe, non-enumerable ticket code (`PROPOSED` P-01 format)."""
        target_year = year or datetime.now(_WIB_TZ).year
        suffix = "".join(secrets.choice(_TICKET_ALPHABET) for _ in range(8))
        return f"ASP-UMS-{target_year}-{suffix}"

    @staticmethod
    async def _run_post_submit_hook(aspiration_id: int) -> str:
        """Isolated post-commit downstream hook (placeholder for future ML wave; never affects DB save)."""
        _ = aspiration_id
        return "pending"

    @staticmethod
    async def validate_and_resolve_location(
        session: AsyncSession,
        *,
        lokasi_id: Optional[int],
        lokasi_lainnya: Optional[str],
    ) -> tuple[Optional[int], Optional[str]]:
        if lokasi_id is not None and lokasi_lainnya is not None:
            raise ValidationException(
                message="Pilih salah satu: lokasi terdaftar atau lokasi lainnya, tidak boleh keduanya.",
                code="INVALID_LOCATION_COMBINATION",
            )
        if lokasi_id is not None:
            lokasi = await MasterLookupRepository.get_active_lokasi(session, lokasi_id)
            if lokasi is None:
                raise NotFoundException(
                    message="Lokasi kejadian terdaftar tidak ditemukan atau tidak aktif.",
                    code="LOCATION_NOT_FOUND",
                )
            return lokasi.id, None
        if lokasi_lainnya is not None:
            if len(lokasi_lainnya) < 3:
                raise ValidationException(
                    message="Lokasi lainnya minimal 3 karakter.",
                    code="VALIDATION_ERROR",
                )
            return None, lokasi_lainnya
        return None, None

    @classmethod
    async def _validate_and_resolve_location(
        cls,
        session: AsyncSession,
        payload: PublicAspirationCreateRequest,
    ) -> tuple[Optional[int], Optional[str]]:
        return await cls.validate_and_resolve_location(
            session,
            lokasi_id=payload.lokasi_id,
            lokasi_lainnya=payload.lokasi_lainnya,
        )

    @staticmethod
    async def validate_and_resolve_faculty_prodi(
        session: AsyncSession,
        *,
        fakultas_id: Optional[int],
        program_studi_id: Optional[int],
    ) -> tuple[Optional[int], Optional[int]]:
        resolved_fakultas_id = fakultas_id
        resolved_prodi_id = program_studi_id

        if resolved_fakultas_id is not None:
            fak = await MasterLookupRepository.get_active_fakultas(session, resolved_fakultas_id)
            if fak is None:
                raise NotFoundException(
                    message="Fakultas tidak ditemukan atau tidak aktif.",
                    code="FACULTY_NOT_FOUND",
                )

        if resolved_prodi_id is not None:
            prodi = await MasterLookupRepository.get_active_program_studi(
                session,
                resolved_prodi_id,
            )
            if prodi is None:
                raise NotFoundException(
                    message="Program studi tidak ditemukan atau tidak aktif.",
                    code="STUDY_PROGRAM_NOT_FOUND",
                )
            if resolved_fakultas_id is not None and prodi.fakultas_id != resolved_fakultas_id:
                raise ValidationException(
                    message="Program studi yang dipilih tidak sesuai dengan fakultas yang dipilih.",
                    code="FACULTY_STUDY_PROGRAM_MISMATCH",
                )
            if resolved_fakultas_id is None:
                parent_fak = await MasterLookupRepository.get_active_fakultas(
                    session,
                    prodi.fakultas_id,
                )
                if parent_fak is None:
                    raise NotFoundException(
                        message="Fakultas induk program studi tidak aktif.",
                        code="FACULTY_NOT_FOUND",
                    )
                resolved_fakultas_id = parent_fak.id

        return resolved_fakultas_id, resolved_prodi_id

    @classmethod
    async def _validate_and_resolve_faculty_prodi(
        cls,
        session: AsyncSession,
        *,
        fakultas_id: Optional[int],
        program_studi_id: Optional[int],
    ) -> tuple[Optional[int], Optional[int]]:
        return await cls.validate_and_resolve_faculty_prodi(
            session,
            fakultas_id=fakultas_id,
            program_studi_id=program_studi_id,
        )

    @classmethod
    async def _resolve_identity_fields(
        cls,
        session: AsyncSession,
        payload: PublicAspirationCreateRequest,
        current_user: Optional[Pengguna],
    ) -> dict:
        """Enforce the 3 decided submission identity models server-side (business-rules.md §3)."""
        # Model 1 (a & b): Anonymous (with or without login)
        if payload.is_anonymous:
            email_val: Optional[str] = None
            wa_val: Optional[str] = None
            if payload.email_pelapor is not None:
                email_val, _ = _validate_student_email(payload.email_pelapor)
            if payload.whatsapp_pelapor is not None:
                wa_val = _validate_whatsapp(payload.whatsapp_pelapor)
            return {
                "mode_identitas": ModeIdentitas.ANONIM,
                "pelapor_id": current_user.id if current_user is not None else None,
                "nama_pelapor": None,
                "nim_pelapor": None,
                "email_pelapor": email_val,
                "whatsapp_pelapor": wa_val,
                "fakultas_id": None,
                "program_studi_id": None,
            }

        # Model 3: Non-Anonymous WITH Login (auto-fill from account + optional profil_mahasiswa)
        if current_user is not None:
            mhs_profile = (
                current_user.profil_mahasiswa
                if (
                    current_user.profil_mahasiswa is not None
                    and current_user.profil_mahasiswa.deleted_at is None
                )
                else None
            )
            profile_fak_id = mhs_profile.fakultas_id if mhs_profile is not None else None
            profile_prodi_id = mhs_profile.program_studi_id if mhs_profile is not None else None
            profile_wa = mhs_profile.nomor_whatsapp if mhs_profile is not None else None

            candidate_fak = profile_fak_id if profile_fak_id is not None else payload.fakultas_id
            candidate_prodi = (
                profile_prodi_id if profile_prodi_id is not None else payload.program_studi_id
            )
            fakultas_id, prodi_id = await cls._validate_and_resolve_faculty_prodi(
                session,
                fakultas_id=candidate_fak,
                program_studi_id=candidate_prodi,
            )

            wa_val = profile_wa
            if wa_val is None and payload.whatsapp_pelapor is not None:
                wa_val = _validate_whatsapp(payload.whatsapp_pelapor)

            return {
                "mode_identitas": ModeIdentitas.TERIDENTIFIKASI,
                "pelapor_id": current_user.id,
                "nama_pelapor": current_user.nama,
                "nim_pelapor": current_user.nomor_induk,
                "email_pelapor": current_user.email.strip().lower(),
                "whatsapp_pelapor": wa_val,
                "fakultas_id": fakultas_id,
                "program_studi_id": prodi_id,
            }

        # Model 2: Non-Anonymous WITHOUT Login (all identity & contact fields optional;
        # validate format if supplied and enforce email-NIM local-part match when both exist)
        nama_clean: Optional[str] = None
        if payload.nama_pelapor is not None:
            if len(payload.nama_pelapor) < 2:
                raise ValidationException(
                    message="Nama lengkap minimal 2 karakter jika diisi.",
                    code="VALIDATION_ERROR",
                )
            nama_clean = payload.nama_pelapor

        nim_clean: Optional[str] = None
        if payload.nim_pelapor is not None:
            nim_clean = _validate_nim(payload.nim_pelapor)

        email_clean: Optional[str] = None
        if payload.email_pelapor is not None:
            email_clean, email_local_nim = _validate_student_email(payload.email_pelapor)
            if nim_clean is not None and email_local_nim != nim_clean.lower():
                raise ValidationException(
                    message="NIM pada email mahasiswa tidak sesuai dengan NIM yang diinput.",
                    code="EMAIL_NIM_MISMATCH",
                )

        wa_clean: Optional[str] = None
        if payload.whatsapp_pelapor is not None:
            wa_clean = _validate_whatsapp(payload.whatsapp_pelapor)

        fakultas_id, prodi_id = await cls._validate_and_resolve_faculty_prodi(
            session,
            fakultas_id=payload.fakultas_id,
            program_studi_id=payload.program_studi_id,
        )
        return {
            "mode_identitas": ModeIdentitas.TERIDENTIFIKASI,
            "pelapor_id": None,
            "nama_pelapor": nama_clean,
            "nim_pelapor": nim_clean,
            "email_pelapor": email_clean,
            "whatsapp_pelapor": wa_clean,
            "fakultas_id": fakultas_id,
            "program_studi_id": prodi_id,
        }

    @classmethod
    async def submit_aspiration(
        cls,
        session: AsyncSession,
        *,
        payload: PublicAspirationCreateRequest,
        captcha_verifier: CaptchaVerifier,
        current_user: Optional[Pengguna],
        client_ip: Optional[str],
        prepared_attachment: Optional[PreparedAttachment] = None,
    ) -> PublicAspirationCreateResponse:
        """Validate CAPTCHA & rules, persist aspiration atomically, then invoke isolated post-commit hook."""
        # 1. Server-side CAPTCHA verification BEFORE any DB write or file persistence
        await captcha_verifier.verify(payload.captcha_token, remote_ip=client_ip)

        # 2. Validate incident date (optional; must not be in the future)
        validate_incident_date(payload.tanggal_kejadian)

        # 3. Validate 3-option location & 3 identity models
        lokasi_id, lokasi_lainnya = await cls._validate_and_resolve_location(session, payload)
        identity = await cls._resolve_identity_fields(session, payload, current_user)

        # 4. Generate secret access code ONLY for non-login submissions (stored hashed via HMAC-SHA256)
        raw_access_code: Optional[str] = None
        access_code_hash: Optional[str] = None
        if current_user is None:
            raw_access_code = generate_access_code()
            access_code_hash = hash_access_code(raw_access_code)

        ip_hash = hash_client_ip(client_ip)

        # 5. Persist binary attachment outside webroot (cleaned up automatically if DB commit fails)
        written_attachment_path = None
        if prepared_attachment is not None:
            written_attachment_path = write_private_attachment(prepared_attachment)

        # 6. Atomic DB transaction with concurrency-safe savepoint retry on unique ticket collision
        saved_aspiration: Optional[Aspirasi] = None
        try:
            for attempt in range(1, _MAX_TICKET_GENERATION_ATTEMPTS + 1):
                candidate_ticket = cls.generate_ticket_code()
                aspiration_row = Aspirasi(
                    kode_pelacakan=candidate_ticket,
                    judul=payload.judul,
                    isi=payload.isi,
                    mode_identitas=identity["mode_identitas"],
                    is_rahasia=False,  # PROPOSED — never activated as final rule in Wave 4.2
                    is_publik=False,   # DECIDED — privacy by default
                    nama_pelapor=identity["nama_pelapor"],
                    nim_pelapor=identity["nim_pelapor"],
                    email_pelapor=identity["email_pelapor"],
                    whatsapp_pelapor=identity["whatsapp_pelapor"],
                    fakultas_id=identity["fakultas_id"],
                    program_studi_id=identity["program_studi_id"],
                    lokasi_id=lokasi_id,
                    lokasi_lainnya=lokasi_lainnya,
                    tanggal_kejadian=payload.tanggal_kejadian,
                    kode_akses_hash=access_code_hash,
                    kode_akses_expires_at=None,
                    ip_pengirim_hash=ip_hash,
                    kategori_id=None,  # DECIDED — student never picks category; ML/HITL assigns later
                    komisi_pengawal=MVP_OPERATIONAL_COMMISSION_LABEL,
                    pelapor_id=identity["pelapor_id"],
                    status_verifikasi=StatusVerifikasi.MENUNGGU_VERIFIKASI,
                    status=StatusAspirasi.DITERIMA,
                    urgensi=UrgensiAspirasi.SEDANG,
                    catatan_terakhir=_INITIAL_TIMELINE_NOTE,
                )
                initial_history = RiwayatStatus(
                    pengguna_id=None,
                    status=StatusAspirasi.DITERIMA,
                    status_verifikasi=StatusVerifikasi.MENUNGGU_VERIFIKASI.value,
                    aksi_label="Aspirasi Diterima",
                    catatan_publik=_INITIAL_TIMELINE_NOTE,
                    tampil_publik=True,
                )
                attachment_row = (
                    Lampiran(
                        nama_file=prepared_attachment.original_filename,
                        storage_key=prepared_attachment.storage_key,
                        url_file=None,
                        mime_type=prepared_attachment.mime_type,
                        ukuran_kb=prepared_attachment.ukuran_kb,
                        tipe_lampiran=TipeLampiran.BUKTI_PELAPOR,
                    )
                    if prepared_attachment is not None
                    else None
                )
                try:
                    async with session.begin_nested():
                        saved_aspiration = await AspirationRepository.create_aspiration_bundle(
                            session,
                            aspiration=aspiration_row,
                            initial_history=initial_history,
                            attachment=attachment_row,
                        )
                    break
                except IntegrityError as exc:
                    err_msg = str(exc.orig or exc).lower()
                    is_ticket_collision = (
                        "uq_aspirasi_tiket" in err_msg or "kode_pelacakan" in err_msg
                    )
                    if is_ticket_collision and attempt < _MAX_TICKET_GENERATION_ATTEMPTS:
                        logger.warning(
                            "Ticket code collision encountered on attempt=%d; retrying",
                            attempt,
                        )
                        continue
                    if is_ticket_collision:
                        raise ConflictException(
                            message="Gagal menghasilkan nomor tiket unik. Silakan coba lagi.",
                            code="TICKET_GENERATION_CONFLICT",
                        ) from exc
                    raise

            await session.commit()
            assert saved_aspiration is not None
            await session.refresh(saved_aspiration)
        except Exception:
            await session.rollback()
            cleanup_private_attachment(written_attachment_path)
            raise

        # Snapshot committed fields before post-commit ML transaction so rollback on ML failure
        # can never trigger lazy-reload MissingGreenlet errors or affect the saved aspiration.
        saved_id = int(saved_aspiration.id)
        saved_kode_pelacakan = saved_aspiration.kode_pelacakan
        saved_status = saved_aspiration.status.value
        saved_status_verifikasi = saved_aspiration.status_verifikasi.value
        saved_is_anonymous = saved_aspiration.is_anonymous
        saved_is_publik = bool(saved_aspiration.is_publik)
        saved_created_at = saved_aspiration.created_at
        saved_judul = saved_aspiration.judul
        saved_isi = saved_aspiration.isi

        # Log strictly non-sensitive metadata (NEVER log PII, content, kode_akses, or captcha_token)
        logger.info(
            "Aspiration submitted successfully (aspiration_id=%d, mode=%s, has_account=%s, has_attachment=%s)",
            saved_id,
            saved_aspiration.mode_identitas.value,
            saved_aspiration.pelapor_id is not None,
            prepared_attachment is not None,
        )

        # 7. Run isolated post-commit ML classification (failure NEVER rolls back saved aspiration)
        ml_status = "gagal"
        try:
            hook_status = await cls._run_post_submit_hook(saved_id)
            if hook_status == "pending":
                from app.modules.classification.services.classification_service import (
                    ClassificationService,
                )

                prediction_row = await ClassificationService.classify_after_submit(
                    session,
                    aspiration_id=saved_id,
                    judul=saved_judul,
                    isi=saved_isi,
                )
                ml_status = prediction_row.status_inferensi.value
            else:
                ml_status = hook_status
        except Exception as exc:
            try:
                await session.rollback()
            except Exception:
                pass
            ml_status = "deferred"
            logger.error(
                "Post-submit downstream processing failed after DB commit (aspiration_id=%d, exc_type=%s)",
                saved_id,
                type(exc).__name__,
            )

        return PublicAspirationCreateResponse(
            id=saved_id,
            kode_pelacakan=saved_kode_pelacakan,
            kode_akses=raw_access_code,
            kode_akses_notice=_KODE_AKSES_NOTICE if raw_access_code is not None else None,
            status=saved_status,
            status_verifikasi=saved_status_verifikasi,
            is_anonymous=saved_is_anonymous,
            is_publik=saved_is_publik,
            ml_status=ml_status,
            lampiran_count=1 if prepared_attachment is not None else 0,
            created_at=saved_created_at,
            message="Aspirasi berhasil dikirim.",
        )

    @staticmethod
    async def track_by_ticket_and_code(
        session: AsyncSession,
        payload: PublicTrackRequest,
    ) -> PublicTrackResponse:
        """Verify 2-factor ticket + hashed access code with per-ticket brute-force protection & 30d expiry."""
        ticket_bucket = _ticket_rate_limit_bucket(payload.kode_pelacakan)
        ticket_rule = parse_rate_limit(settings.RATE_LIMIT_PUBLIC_TRACK_TICKET)

        # Fail closed (503) if Redis unavailable; 429 if per-ticket failure quota exceeded
        peek_decision = await default_rate_limiter.peek(ticket_bucket, ticket_rule)
        if not peek_decision.allowed:
            raise RateLimitExceededException(
                message="Terlalu banyak percobaan kode akses gagal untuk tiket ini. Silakan coba lagi nanti.",
                retry_after_seconds=peek_decision.retry_after_seconds,
            )

        aspiration = await AspirationRepository.get_by_ticket_for_tracking(
            session,
            payload.kode_pelacakan,
        )
        stored_hash = aspiration.kode_akses_hash if aspiration is not None else None
        is_valid_code = verify_access_code(payload.kode_akses, stored_hash)

        if aspiration is None or not is_valid_code:
            hit_decision = await default_rate_limiter.check(ticket_bucket, ticket_rule)
            logger.warning("Public 2FA aspiration tracking verification failed")
            if not hit_decision.allowed:
                raise RateLimitExceededException(
                    message="Terlalu banyak percobaan kode akses gagal untuk tiket ini. Silakan coba lagi nanti.",
                    retry_after_seconds=hit_decision.retry_after_seconds,
                )
            raise UnauthorizedException(
                message="Nomor tiket atau kode akses rahasia tidak valid.",
                code="ACCESS_CODE_INVALID",
            )

        # Valid ticket & access code -> clear failure bucket before checking expiration
        await default_rate_limiter.clear(ticket_bucket)

        if is_access_code_expired(aspiration):
            raise GoneException(
                message=(
                    "Kode akses pelacakan telah kedaluwarsa (melebihi 30 hari setelah aspirasi selesai). "
                    "Data aspirasi tetap tersimpan sebagai arsip."
                ),
                code="ACCESS_CODE_EXPIRED",
            )

        status_publik, progress_percent = map_public_status_and_progress(
            aspiration.status_verifikasi,
            aspiration.status,
        )
        public_timeline = _build_public_timeline(aspiration)
        survey_submitted = (
            aspiration.survei_kepuasan is not None
            and aspiration.survei_kepuasan.deleted_at is None
        )

        latest_public_summary = (
            public_timeline[-1].catatan_publik
            if public_timeline
            else aspiration.catatan_terakhir
        )

        return PublicTrackResponse(
            item=PublicTrackItemResponse(
                kode_pelacakan=aspiration.kode_pelacakan,
                judul=aspiration.judul,
                kategori=aspiration.kategori.nama if aspiration.kategori is not None else None,
                status=aspiration.status.value,
                status_verifikasi=aspiration.status_verifikasi.value,
                status_publik=status_publik,
                progress_percent=progress_percent,
                is_publik=aspiration.is_publik,
                ringkasan_terakhir=latest_public_summary,
                created_at=aspiration.created_at,
                updated_at=aspiration.updated_at,
            ),
            public_timeline=public_timeline,
            survey_submitted=survey_submitted,
            can_submit_survey=can_submit_survey(
                aspiration,
                survey_submitted=survey_submitted,
                is_owner_session=False,
            ),
        )

    @staticmethod
    async def list_public_published(
        session: AsyncSession,
        *,
        page: int,
        limit: int,
        search: Optional[str] = None,
        status: Optional[str] = None,
        category_id: Optional[int] = None,
        year: Optional[int] = None,
    ) -> PublicFeedListResponse:
        """Return paginated published (`is_publik=True`) aspirations without PII or internal unit_tujuan."""
        search_clean = search.strip() if isinstance(search, str) and search.strip() else None

        status_canonical: Optional[str] = None
        if isinstance(status, str) and status.strip():
            key = status.strip().lower()
            status_canonical = _VALID_PUBLIC_FEED_STATUSES.get(key)
            if status_canonical is None:
                raise ValidationException(
                    message=(
                        "Filter status tidak valid. Gunakan: Menunggu Verifikasi, "
                        "Diverifikasi, Dalam Penanganan, Menunggu Tindak Lanjut, Selesai, atau Ditolak."
                    ),
                    code="VALIDATION_ERROR",
                )

        if year is not None and (year < 2000 or year > 2100):
            raise ValidationException(
                message="Parameter filter tahun tidak valid.",
                code="VALIDATION_ERROR",
            )

        records, total_items = await AspirationRepository.list_published_public(
            session,
            page=page,
            limit=limit,
            search=search_clean,
            status_publik=status_canonical,
            category_id=category_id,
            year=year,
        )
        items: List[PublicFeedItemResponse] = []
        for asp in records:
            status_publik, progress_percent = map_public_status_and_progress(
                asp.status_verifikasi,
                asp.status,
            )
            pub_tl = _build_public_timeline(asp)
            items.append(
                PublicFeedItemResponse(
                    kode_pelacakan=asp.kode_pelacakan,
                    judul=asp.judul,
                    kategori=asp.kategori.nama if asp.kategori is not None else None,
                    status=asp.status.value,
                    status_verifikasi=asp.status_verifikasi.value,
                    status_publik=status_publik,
                    progress_percent=progress_percent,
                    ringkasan_terakhir=(
                        pub_tl[-1].catatan_publik if pub_tl else asp.catatan_terakhir
                    ),
                    created_at=asp.created_at,
                    updated_at=asp.updated_at,
                    public_timeline=pub_tl,
                )
            )

        return PublicFeedListResponse(
            data=items,
            meta=build_pagination_meta(page, limit, total_items),
        )

    @staticmethod
    async def list_my_aspirations(
        session: AsyncSession,
        *,
        current_user: Pengguna,
        page: int,
        limit: int,
    ) -> MyAspirationListResponse:
        """List permanent account aspiration history for the logged-in user (no 30-day expiry)."""
        records, total_items = await AspirationRepository.list_by_reporter(
            session,
            reporter_id=current_user.id,
            page=page,
            limit=limit,
        )
        items: List[MyAspirationSummaryResponse] = []
        for asp in records:
            status_publik, progress_percent = map_public_status_and_progress(
                asp.status_verifikasi,
                asp.status,
            )
            active_attachments = [
                att for att in (asp.lampiran or []) if att.deleted_at is None
            ]
            items.append(
                MyAspirationSummaryResponse(
                    id=asp.id,
                    kode_pelacakan=asp.kode_pelacakan,
                    judul=asp.judul,
                    kategori=asp.kategori.nama if asp.kategori is not None else None,
                    status=asp.status.value,
                    status_verifikasi=asp.status_verifikasi.value,
                    status_publik=status_publik,
                    progress_percent=progress_percent,
                    is_anonymous=asp.is_anonymous,
                    is_publik=asp.is_publik,
                    tanggal_kejadian=asp.tanggal_kejadian,
                    lampiran_count=len(active_attachments),
                    created_at=asp.created_at,
                    updated_at=asp.updated_at,
                )
            )

        return MyAspirationListResponse(
            data=items,
            meta=build_pagination_meta(page, limit, total_items),
        )

    @staticmethod
    async def get_my_aspiration_detail(
        session: AsyncSession,
        *,
        current_user: Pengguna,
        aspiration_id: int,
    ) -> MyAspirationDetailResponse:
        """Return detailed aspiration view strictly owned by the authenticated reporter."""
        asp = await AspirationRepository.get_by_id_for_reporter(
            session,
            aspiration_id=aspiration_id,
            reporter_id=current_user.id,
        )
        if asp is None:
            raise NotFoundException(
                message="Aspirasi tidak ditemukan pada riwayat akun Anda.",
                code="ASPIRATION_NOT_FOUND",
            )

        status_publik, progress_percent = map_public_status_and_progress(
            asp.status_verifikasi,
            asp.status,
        )
        active_attachments = [
            att for att in (asp.lampiran or []) if att.deleted_at is None
        ]
        lokasi_label: Optional[str] = None
        if asp.lokasi is not None:
            lokasi_label = (
                f"{asp.lokasi.nama_gedung} - {asp.lokasi.lantai}"
                if asp.lokasi.lantai
                else asp.lokasi.nama_gedung
            )
        survey_submitted = (
            asp.survei_kepuasan is not None and asp.survei_kepuasan.deleted_at is None
        )

        return MyAspirationDetailResponse(
            id=asp.id,
            kode_pelacakan=asp.kode_pelacakan,
            judul=asp.judul,
            isi=asp.isi,
            kategori=asp.kategori.nama if asp.kategori is not None else None,
            lokasi_id=asp.lokasi_id,
            lokasi_label=lokasi_label,
            lokasi_lainnya=asp.lokasi_lainnya,
            tanggal_kejadian=asp.tanggal_kejadian,
            status=asp.status.value,
            status_verifikasi=asp.status_verifikasi.value,
            status_publik=status_publik,
            progress_percent=progress_percent,
            is_anonymous=asp.is_anonymous,
            is_publik=asp.is_publik,
            ringkasan_terakhir=asp.catatan_terakhir,
            lampiran_count=len(active_attachments),
            public_timeline=_build_public_timeline(asp),
            survey_submitted=survey_submitted,
            can_submit_survey=can_submit_survey(
                asp,
                survey_submitted=survey_submitted,
                is_owner_session=True,
            ),
            created_at=asp.created_at,
            updated_at=asp.updated_at,
        )

    @staticmethod
    async def submit_public_survey(
        session: AsyncSession,
        *,
        ticket_code: str,
        payload: PublicSurveyCreateRequest,
        current_user: Optional[Pengguna],
    ) -> PublicSurveyResponse:
        """Record a post-resolution satisfaction survey once per ticket via owner session OR 2FA code."""
        normalized_ticket = ticket_code.strip().upper()
        if len(normalized_ticket) < 4:
            raise BadRequestException(
                message="Nomor tiket pelacakan tidak valid.",
                code="INVALID_TICKET_CODE",
            )

        if payload.kode_akses is not None:
            ticket_bucket = _ticket_rate_limit_bucket(normalized_ticket)
            ticket_rule = parse_rate_limit(settings.RATE_LIMIT_PUBLIC_TRACK_TICKET)
            peek_decision = await default_rate_limiter.peek(ticket_bucket, ticket_rule)
            if not peek_decision.allowed:
                raise RateLimitExceededException(
                    message=(
                        "Terlalu banyak percobaan kode akses gagal untuk tiket ini. "
                        "Silakan coba lagi nanti."
                    ),
                    retry_after_seconds=peek_decision.retry_after_seconds,
                )

            aspiration = await AspirationRepository.get_by_ticket_for_tracking(
                session,
                normalized_ticket,
            )
            stored_hash = aspiration.kode_akses_hash if aspiration is not None else None
            is_valid_code = verify_access_code(payload.kode_akses, stored_hash)
            if aspiration is None or not is_valid_code:
                hit_decision = await default_rate_limiter.check(ticket_bucket, ticket_rule)
                logger.warning("Public 2FA survey verification failed")
                if not hit_decision.allowed:
                    raise RateLimitExceededException(
                        message=(
                            "Terlalu banyak percobaan kode akses gagal untuk tiket ini. "
                            "Silakan coba lagi nanti."
                        ),
                        retry_after_seconds=hit_decision.retry_after_seconds,
                    )
                raise UnauthorizedException(
                    message="Nomor tiket atau kode akses rahasia tidak valid.",
                    code="ACCESS_CODE_INVALID",
                )

            await default_rate_limiter.clear(ticket_bucket)

            if is_access_code_expired(aspiration):
                raise GoneException(
                    message=(
                        "Kode akses telah kedaluwarsa (melebihi 30 hari setelah aspirasi selesai). "
                        "Data aspirasi tetap tersimpan sebagai arsip."
                    ),
                    code="ACCESS_CODE_EXPIRED",
                )
        else:
            if current_user is None:
                raise UnauthorizedException(
                    message=(
                        "Harap login sebagai pemilik aspirasi atau sertakan kode akses rahasia yang valid."
                    ),
                    code="SURVEY_AUTH_REQUIRED",
                )
            aspiration = await AspirationRepository.get_by_ticket_for_tracking(
                session,
                normalized_ticket,
            )
            if aspiration is None:
                raise NotFoundException(
                    message="Aspirasi tidak ditemukan.",
                    code="ASPIRATION_NOT_FOUND",
                )
            if aspiration.pelapor_id != current_user.id:
                raise ForbiddenException(
                    message="Anda tidak memiliki akses untuk mengisi survei aspirasi ini.",
                    code="FORBIDDEN_ACCESS",
                )

        if aspiration.status != StatusAspirasi.SELESAI:
            raise ConflictException(
                message="Survei kepuasan hanya dapat diisi setelah aspirasi berstatus Selesai.",
                code="SURVEY_NOT_ELIGIBLE",
            )

        already_submitted = (
            aspiration.survei_kepuasan is not None
            and aspiration.survei_kepuasan.deleted_at is None
        )
        if already_submitted:
            raise ConflictException(
                message="Survei kepuasan untuk aspirasi ini sudah pernah dikirim.",
                code="SURVEY_ALREADY_SUBMITTED",
            )

        aspiration_id = aspiration.id
        aspiration_ticket = aspiration.kode_pelacakan
        try:
            survey = await AspirationRepository.create_survey_record(
                session,
                aspirasi_id=aspiration_id,
                skor_bintang=payload.skor_bintang,
                ulasan=payload.ulasan,
            )
            survey_id = survey.id
            created_at = (
                survey.created_at.astimezone(timezone.utc)
                if survey.created_at.tzinfo is not None
                else survey.created_at.replace(tzinfo=timezone.utc)
            )
            await session.commit()
        except IntegrityError as exc:
            await session.rollback()
            raise ConflictException(
                message="Survei kepuasan untuk aspirasi ini sudah pernah dikirim.",
                code="SURVEY_ALREADY_SUBMITTED",
            ) from exc

        logger.info("Public satisfaction survey submitted (aspiration_id=%d)", aspiration_id)
        return PublicSurveyResponse(
            id=survey_id,
            kode_pelacakan=aspiration_ticket,
            skor_bintang=payload.skor_bintang,
            survey_submitted=True,
            created_at=created_at,
        )

    @staticmethod
    async def get_public_statistics(
        session: AsyncSession,
        *,
        period: Optional[str] = "all",
    ) -> PublicStatisticsResponse:
        """Compute strictly aggregate, PII-free public transparency statistics over UTC windows."""
        period_key, period_start, period_end = parse_utc_period(
            period,
            allow_empty_as_all=False,
        )
        now_utc = datetime.now(timezone.utc)
        month_keys, trend_start, trend_end = build_utc_month_window(
            period_key,
            period_start,
            period_end,
            now_utc,
            default_months=6,
        )

        raw = await AspirationRepository.get_public_statistics(
            session,
            period_start_utc=period_start,
            period_end_utc=period_end,
            trend_start_utc=trend_start,
            trend_end_utc=trend_end,
        )

        status_counts: dict[str, int] = {
            str(r["status_publik"]): int(r["total"] or 0)
            for r in raw["status_rows"]
        }
        total_aspirasi = sum(status_counts.values())
        menunggu_verifikasi = status_counts.get("Menunggu Verifikasi", 0)
        selesai = status_counts.get("Selesai", 0)
        ditolak = status_counts.get("Ditolak", 0)
        sedang_diproses = (
            status_counts.get("Diverifikasi", 0)
            + status_counts.get("Dalam Penanganan", 0)
            + status_counts.get("Menunggu Tindak Lanjut", 0)
        )
        completion_rate = (
            round((selesai / total_aspirasi) * 100.0, 1)
            if total_aspirasi > 0
            else 0.0
        )
        survey_count = raw["survey_count"]
        survey_avg = raw["survey_avg"]

        summary = PublicStatisticsSummary(
            total_aspirasi=total_aspirasi,
            menunggu_verifikasi=menunggu_verifikasi,
            sedang_diproses=sedang_diproses,
            selesai=selesai,
            ditolak=ditolak,
            tingkat_penyelesaian_persen=completion_rate,
            rata_rata_penyelesaian_hari=raw["avg_days"],
            survei_total_responden=survey_count,
            survei_rata_rata_bintang=survey_avg,
            survei_status="Tersedia" if survey_count > 0 else "Belum Tersedia",
        )

        def _pct(part: int) -> float:
            return round((part / total_aspirasi) * 100.0, 1) if total_aspirasi > 0 else 0.0

        by_category = [
            PublicCategoryStatItem(
                kategori_id=r["kategori_id"],
                kategori_nama=str(r["kategori_nama"]),
                total=int(r["total"] or 0),
                selesai=int(r["selesai"] or 0),
                persentase=_pct(int(r["total"] or 0)),
            )
            for r in raw["category_rows"]
        ]

        ordered_status_labels = (
            "Menunggu Verifikasi",
            "Diverifikasi",
            "Dalam Penanganan",
            "Menunggu Tindak Lanjut",
            "Selesai",
            "Ditolak",
        )
        by_status = [
            PublicStatusStatItem(
                status_publik=label,
                total=status_counts.get(label, 0),
                persentase=_pct(status_counts.get(label, 0)),
            )
            for label in ordered_status_labels
            if status_counts.get(label, 0) > 0
        ]

        by_location = [
            PublicLocationStatItem(
                lokasi_label=str(r["lokasi_label"]),
                total=int(r["total"] or 0),
                persentase=_pct(int(r["total"] or 0)),
            )
            for r in raw["location_rows"]
        ]

        monthly_trends = [
            PublicMonthlyTrendItem(
                bulan=ym,
                label=format_month_label_id(ym),
                total_masuk=raw["inflow_map"].get(ym, 0),
                total_selesai=raw["done_map"].get(ym, 0),
            )
            for ym in month_keys
        ]

        return PublicStatisticsResponse(
            period=period_key,
            summary=summary,
            by_category=by_category,
            by_status=by_status,
            by_location=by_location,
            monthly_trends=monthly_trends,
        )
