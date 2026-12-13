from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import math
from pathlib import Path
import secrets
from typing import List, Optional, Tuple

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import (
    BadRequestException,
    ConflictException,
    ForbiddenException,
    NotFoundException,
    ValidationException,
)
from app.core.logging import get_logger
from app.core.response import PaginationMeta, build_pagination_meta
from app.modules.aspirations.models import (
    Aspirasi,
    ModeIdentitas,
    StatusAspirasi,
    StatusVerifikasi,
    UrgensiAspirasi,
)
from app.modules.aspirations.privacy import (
    AspirationPrivacyPolicy,
    map_public_status_and_progress,
)
from app.modules.aspirations.service import (
    AspirationService,
    validate_incident_date,
    validate_nim,
    validate_student_email,
    validate_whatsapp,
)
from app.modules.classification.services.classification_service import ClassificationService
from app.modules.master.query_helpers import TargetUnitFilterSpec
from app.modules.rbac.constants import (
    MVP_OPERATIONAL_COMMISSION_LABEL,
    PermissionCode,
    is_commission_in_mvp_scope,
)
from app.modules.rbac.service import AuthorizationContext, RbacService
from app.modules.users.models import KetersediaanPengurus, Pengguna, PeranPengguna
from app.modules.workflow.models import RiwayatPenugasan, RiwayatStatus
from app.modules.workflow.repository import WorkflowRepository
from app.modules.workflow.schemas import (
    AspirationVerifyUpdateRequest,
    AssignCasePicRequest,
    AssignCasePicResponse,
    AttachmentMetadataSummary,
    CaseHistoryResponse,
    CaseTimelineEventItem,
    DashboardAspirationDetailItem,
    DashboardAspirationDetailResponse,
    DashboardAspirationListItem,
    DashboardAspirationListResponse,
    DashboardAspirationMutationResponse,
    DashboardManualAspirationCreateRequest,
    InternalReporterListSummary,
    PicWorkloadWarning,
    PromoteAspirationRequest,
    RestrictedContactDetail,
    StaffActorSummary,
    UpdateCaseRequest,
    WorkflowAssignmentHistoryItem,
    WorkflowStatusHistoryItem,
)
from app.modules.workflow.transitions import (
    VerificationAction,
    compute_sla_deadline,
    validate_case_status_transition,
    validate_promotion_eligibility,
    validate_verification_transition,
)

logger = get_logger(__name__)

_CASE_NUMBER_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_MAX_CASE_NUMBER_RETRIES = 8
_VALID_SORT_ORDERS = frozenset({"asc", "desc"})
_ALLOWED_PIC_ROLES = frozenset({PeranPengguna.ANGGOTA, PeranPengguna.KOORDINATOR})


@dataclass(frozen=True)
class ResolvedAttachmentDownload:
    """Validated filesystem target and HTTP metadata for private attachment download."""

    file_path: Path
    filename: str
    media_type: str


class WorkflowService:
    """Commission I aspiration verification, case promotion, PIC assignment, and handling service."""

    # -----------------------------------------------------------------------
    # Shared Serialization & Filter Helpers
    # -----------------------------------------------------------------------

    @staticmethod
    def generate_case_number(*, now_utc: Optional[datetime] = None) -> str:
        """Generate a unique collision-resistant operational case number (KAS-K1-YYYY-XXXXXXXX)."""
        ts = now_utc or datetime.now(timezone.utc)
        suffix = "".join(secrets.choice(_CASE_NUMBER_ALPHABET) for _ in range(8))
        return f"KAS-K1-{ts.year}-{suffix}"

    @staticmethod
    def _build_pagination_meta(page: int, limit: int, total_items: int) -> PaginationMeta:
        return build_pagination_meta(page, limit, total_items)

    @staticmethod
    def _parse_sort_params(sort_by: str, sort_order: str) -> tuple[str, str]:
        resolved_field = (sort_by or "created_at").strip().lower()
        if resolved_field not in WorkflowRepository.SORT_MAP:
            raise BadRequestException(
                message=(
                    f"Parameter sort_by '{resolved_field}' tidak valid. "
                    f"Pilihan: {', '.join(WorkflowRepository.SORT_MAP.keys())}."
                ),
                code="INVALID_SORT_FIELD",
            )
        resolved_order = (sort_order or "desc").strip().lower()
        if resolved_order not in _VALID_SORT_ORDERS:
            raise BadRequestException(
                message="Parameter sort_order harus bernilai asc atau desc.",
                code="INVALID_SORT_ORDER",
            )
        return resolved_field, resolved_order

    @staticmethod
    def _parse_enum_filter(raw: Optional[str], enum_cls, code: str, label: str):
        if raw is None or not raw.strip() or raw.strip().lower() == "all":
            return None
        cleaned = raw.strip()
        for member in enum_cls:
            if member.value.lower() == cleaned.lower():
                return member
        raise BadRequestException(
            message=f"Parameter filter {label} '{cleaned}' tidak valid.",
            code=code,
        )

    @staticmethod
    def _parse_date_range(
        date_from: Optional[date],
        date_to: Optional[date],
        *,
        label: str = "tanggal",
    ) -> tuple[Optional[datetime], Optional[datetime]]:
        if date_from is not None and date_to is not None and date_from > date_to:
            raise BadRequestException(
                message=f"Rentang filter {label} tidak valid (tanggal awal melebihi tanggal akhir).",
                code="INVALID_DATE_RANGE",
            )
        start_dt = (
            datetime.combine(date_from, time.min) if date_from is not None else None
        )
        end_dt = (
            datetime.combine(date_to, time.max) if date_to is not None else None
        )
        return start_dt, end_dt

    @staticmethod
    def _parse_unit_filter(raw_unit: Optional[str]) -> Optional[str]:
        if raw_unit is None or not raw_unit.strip() or raw_unit.strip().lower() == "all":
            return None
        return ClassificationService.validate_target_unit_value(raw_unit)

    @staticmethod
    async def _resolve_unit_filter_async(
        session: AsyncSession,
        raw_unit: Optional[str],
    ) -> Optional[TargetUnitFilterSpec]:
        return await ClassificationService.resolve_filter_target_unit_spec(
            session,
            raw_unit,
        )

    @staticmethod
    async def _resolve_active_unit_for_write(
        session: AsyncSession,
        raw_unit: Optional[str],
    ) -> tuple[Optional[int], Optional[str]]:
        unit = await ClassificationService.resolve_active_target_unit(session, raw_unit)
        if unit is None:
            return None, None
        return int(unit.id), unit.nama

    @staticmethod
    def _serialize_staff(user: Optional[Pengguna]) -> Optional[StaffActorSummary]:
        if user is None:
            return None
        return StaffActorSummary(
            id=user.id,
            nama=user.nama,
            role=user.peran.value if hasattr(user.peran, "value") else str(user.peran),
        )

    @classmethod
    def _serialize_status_history(
        cls,
        rows: List[RiwayatStatus],
    ) -> List[WorkflowStatusHistoryItem]:
        active_rows = [r for r in rows if r.deleted_at is None]
        active_rows.sort(key=lambda r: (r.created_at, r.id))
        return [
            WorkflowStatusHistoryItem(
                id=r.id,
                status=r.status.value,
                status_verifikasi=r.status_verifikasi,
                aksi_label=r.aksi_label,
                catatan_publik=r.catatan_publik,
                tampil_publik=bool(r.tampil_publik),
                aktor=cls._serialize_staff(r.pengguna),
                created_at=r.created_at,
            )
            for r in active_rows
        ]

    @classmethod
    def _serialize_assignment_history(
        cls,
        rows: List[RiwayatPenugasan],
    ) -> List[WorkflowAssignmentHistoryItem]:
        active_rows = [r for r in rows if r.deleted_at is None]
        active_rows.sort(key=lambda r: (r.created_at, r.id))
        result: List[WorkflowAssignmentHistoryItem] = []
        for r in active_rows:
            pic_baru = cls._serialize_staff(r.pic_baru)
            if pic_baru is None:
                continue
            result.append(
                WorkflowAssignmentHistoryItem(
                    id=r.id,
                    pic_sebelumnya=cls._serialize_staff(r.pic_sebelumnya),
                    pic_baru=pic_baru,
                    ditugaskan_oleh=cls._serialize_staff(r.ditugaskan_oleh),
                    tenggat_tugas=r.tenggat_tugas,
                    catatan=r.catatan,
                    created_at=r.created_at,
                )
            )
        return result

    @staticmethod
    def _classify_status_activity(
        row: RiwayatStatus,
        *,
        prev_status: Optional[str],
        prev_verif: Optional[str],
    ) -> str:
        label = (row.aksi_label or "").strip().lower()
        cur_status = row.status.value
        cur_verif = row.status_verifikasi

        if prev_status == StatusAspirasi.SELESAI.value and cur_status == StatusAspirasi.DITINDAKLANJUTI.value:
            return "reopened"
        if cur_status == StatusAspirasi.SELESAI.value and prev_status != StatusAspirasi.SELESAI.value:
            return "resolved"
        if cur_verif == StatusVerifikasi.DITERUSKAN_KASUS.value and (
            prev_verif != StatusVerifikasi.DITERUSKAN_KASUS.value or "dipromosikan" in label
        ):
            return "promoted"
        if "eskalasi" in label:
            return "escalated"
        if "verifikasi" in label or "informasi tambahan" in label or "ditolak" in label or "aspirasi diterima" in label or "pencatatan manual" in label:
            return "verification"
        if prev_status is not None and cur_status != prev_status:
            return "status_update"
        return "follow_up_note"

    @classmethod
    def _build_unified_timeline(
        cls,
        status_rows: List[RiwayatStatus],
        assignment_rows: List[RiwayatPenugasan],
    ) -> List[CaseTimelineEventItem]:
        active_status = [r for r in status_rows if r.deleted_at is None]
        active_status.sort(key=lambda r: (r.created_at, r.id))

        events: list[tuple[datetime, int, int, CaseTimelineEventItem]] = []
        prev_status: Optional[str] = None
        prev_verif: Optional[str] = None

        for r in active_status:
            cur_status = r.status.value
            activity_type = cls._classify_status_activity(
                r,
                prev_status=prev_status,
                prev_verif=prev_verif,
            )
            events.append(
                (
                    r.created_at,
                    0,
                    r.id,
                    CaseTimelineEventItem(
                        event_id=f"status-{r.id}",
                        jenis_aktivitas=activity_type,
                        aksi_label=r.aksi_label or cur_status,
                        aktor=cls._serialize_staff(r.pengguna),
                        waktu=r.created_at,
                        status_sebelum=prev_status,
                        status_sesudah=cur_status,
                        pic_sebelumnya=None,
                        pic_baru=None,
                        catatan=r.catatan_publik,
                        tampil_publik=bool(r.tampil_publik),
                    ),
                )
            )
            prev_status = cur_status
            prev_verif = r.status_verifikasi

        active_assign = [r for r in assignment_rows if r.deleted_at is None]
        active_assign.sort(key=lambda r: (r.created_at, r.id))
        for r in active_assign:
            pic_baru = cls._serialize_staff(r.pic_baru)
            if pic_baru is None:
                continue
            is_reassign = r.pic_sebelumnya_id is not None
            events.append(
                (
                    r.created_at,
                    1,
                    r.id,
                    CaseTimelineEventItem(
                        event_id=f"assignment-{r.id}",
                        jenis_aktivitas="pic_reassigned" if is_reassign else "pic_assigned",
                        aksi_label="Pengalihan PIC Kasus" if is_reassign else "Penugasan PIC Kasus",
                        aktor=cls._serialize_staff(r.ditugaskan_oleh),
                        waktu=r.created_at,
                        status_sebelum=None,
                        status_sesudah=None,
                        pic_sebelumnya=cls._serialize_staff(r.pic_sebelumnya),
                        pic_baru=pic_baru,
                        catatan=r.catatan,
                        tampil_publik=False,
                    ),
                )
            )

        events.sort(key=lambda item: (item[0], item[1], item[2]))
        return [item[3] for item in events]

    @classmethod
    def _serialize_list_item(cls, row: Aspirasi) -> DashboardAspirationListItem:
        status_publik, progress = map_public_status_and_progress(
            row.status_verifikasi,
            row.status,
        )
        proj = AspirationPrivacyPolicy.project_internal_list_reporter(row)
        return DashboardAspirationListItem(
            id=row.id,
            kode_pelacakan=row.kode_pelacakan,
            nomor_kasus=row.nomor_kasus,
            judul=row.judul,
            kategori_id=row.kategori_id,
            kategori_nama=row.kategori.nama if row.kategori is not None else None,
            unit_tujuan_id=row.unit_tujuan_id,
            unit_tujuan=row.unit_tujuan,
            status_verifikasi=row.status_verifikasi.value,
            status=row.status.value,
            status_publik=status_publik,
            progress_percent=progress,
            urgensi=row.urgensi.value,
            is_publik=bool(row.is_publik),
            dieskalasi=bool(row.dieskalasi),
            pelapor=InternalReporterListSummary(
                is_anonymous=proj.is_anonymous,
                label_pelapor=proj.label_pelapor,
                nama_pelapor=proj.nama_pelapor,
                nim_pelapor=proj.nim_pelapor,
            ),
            penanggung_jawab=cls._serialize_staff(row.penanggung_jawab),
            tenggat_sla=row.tenggat_sla,
            selesai_pada=row.selesai_pada,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @classmethod
    def _serialize_detail_item(
        cls,
        row: Aspirasi,
        actor_ctx: AuthorizationContext,
    ) -> DashboardAspirationDetailItem:
        # Enforces RBAC + PIC BOLA + anonymous identity stripping
        contact = AspirationPrivacyPolicy.resolve_reporter_contact_for_actor(row, actor_ctx)
        status_publik, progress = map_public_status_and_progress(
            row.status_verifikasi,
            row.status,
        )
        lokasi_ringkas: Optional[str] = None
        if row.lokasi is not None:
            lokasi_ringkas = (
                f"{row.lokasi.nama_gedung} ({row.lokasi.lantai})"
                if row.lokasi.lantai
                else row.lokasi.nama_gedung
            )

        is_anon = row.is_anonymous
        attachments = [
            AttachmentMetadataSummary(
                id=att.id,
                nama_file=att.nama_file,
                mime_type=att.mime_type,
                ukuran_kb=att.ukuran_kb,
                tipe_lampiran=att.tipe_lampiran.value,
                created_at=att.created_at,
            )
            for att in row.lampiran
            if att.deleted_at is None
        ]

        return DashboardAspirationDetailItem(
            id=row.id,
            kode_pelacakan=row.kode_pelacakan,
            nomor_kasus=row.nomor_kasus,
            judul=row.judul,
            isi=row.isi,
            mode_identitas=row.mode_identitas.value,
            is_anonymous=is_anon,
            is_publik=bool(row.is_publik),
            alasan_pembatasan_publik=row.alasan_pembatasan_publik,
            kategori_id=row.kategori_id,
            kategori_nama=row.kategori.nama if row.kategori is not None else None,
            unit_tujuan_id=row.unit_tujuan_id,
            unit_tujuan=row.unit_tujuan,
            fakultas_id=None if is_anon else row.fakultas_id,
            fakultas_nama=(
                None
                if is_anon or row.fakultas_ref is None
                else row.fakultas_ref.nama
            ),
            program_studi_id=None if is_anon else row.program_studi_id,
            program_studi_nama=(
                None
                if is_anon or row.program_studi_ref is None
                else row.program_studi_ref.nama
            ),
            lokasi_id=row.lokasi_id,
            lokasi_ringkas=lokasi_ringkas,
            lokasi_lainnya=row.lokasi_lainnya,
            tanggal_kejadian=row.tanggal_kejadian,
            status_verifikasi=row.status_verifikasi.value,
            status=row.status.value,
            status_publik=status_publik,
            progress_percent=progress,
            urgensi=row.urgensi.value,
            catatan_verifikasi=row.catatan_verifikasi,
            alasan_penolakan=row.alasan_penolakan,
            diverifikasi_oleh=cls._serialize_staff(row.diverifikasi_oleh),
            diverifikasi_pada=row.diverifikasi_pada,
            dipromosikan_oleh=cls._serialize_staff(row.dipromosikan_oleh),
            dipromosikan_pada=row.dipromosikan_pada,
            penanggung_jawab=cls._serialize_staff(row.penanggung_jawab),
            direspons_pertama_pada=row.direspons_pertama_pada,
            tenggat_sla=row.tenggat_sla,
            selesai_pada=row.selesai_pada,
            dieskalasi=bool(row.dieskalasi),
            tujuan_eskalasi=row.tujuan_eskalasi,
            catatan_terakhir=row.catatan_terakhir,
            hasil_akhir=row.hasil_akhir,
            kontak_tindak_lanjut=RestrictedContactDetail(
                is_anonymous=contact.is_anonymous,
                nama_pelapor=contact.nama_pelapor,
                nim_pelapor=contact.nim_pelapor,
                email_pelapor=contact.email_pelapor,
                whatsapp_pelapor=contact.whatsapp_pelapor,
            ),
            lampiran=attachments,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    async def _resolve_valid_pic(
        session: AsyncSession,
        pic_user_id: int,
    ) -> Tuple[Pengguna, PicWorkloadWarning]:
        pic = await WorkflowRepository.get_pic_candidate_by_id(session, pic_user_id)
        if pic is None:
            raise NotFoundException(
                message="Calon PIC tidak ditemukan.",
                code="PIC_NOT_FOUND",
            )
        if not pic.status_aktif:
            raise ValidationException(
                message="Pengguna yang dipilih berstatus non-aktif dan tidak dapat ditugaskan sebagai PIC.",
                code="PIC_INACTIVE",
            )
        if pic.peran not in _ALLOWED_PIC_ROLES:
            raise ValidationException(
                message=(
                    "PIC kasus hanya boleh ditetapkan kepada pengurus Komisi I aktif "
                    "(anggota atau koordinator)."
                ),
                code="INVALID_PIC_ROLE",
            )

        active_cases = await WorkflowRepository.count_active_cases_for_pic(session, pic.id)
        profile = (
            pic.profil_pengurus
            if (pic.profil_pengurus is not None and pic.profil_pengurus.deleted_at is None)
            else None
        )
        if profile is not None and not is_commission_in_mvp_scope(profile.komisi):
            raise ValidationException(
                message="PIC kasus di luar ruang lingkup operasional Komisi I pada tahap MVP tidak dapat ditugaskan.",
                code="INVALID_PIC_COMMISSION_SCOPE",
            )
        ketersediaan = profile.ketersediaan.value if profile is not None else None
        kapasitas = profile.kapasitas_maksimal if profile is not None else None

        warnings: list[str] = []
        if profile is not None:
            if profile.ketersediaan == KetersediaanPengurus.CUTI_SIDANG:
                warnings.append("PIC berstatus cuti_sidang.")
            elif profile.ketersediaan == KetersediaanPengurus.PADAT:
                warnings.append("PIC berstatus padat.")
            if active_cases >= profile.kapasitas_maksimal:
                warnings.append(
                    f"Beban kasus aktif PIC ({active_cases}) telah mencapai kapasitas maksimal ({profile.kapasitas_maksimal})."
                )

        advisory = PicWorkloadWarning(
            ketersediaan=ketersediaan,
            kasus_aktif=active_cases,
            kapasitas_maksimal=kapasitas,
            peringatan=" ".join(warnings) if warnings else None,
        )
        return pic, advisory

    # -----------------------------------------------------------------------
    # 1. Intake Aspirations Queue & Verification (/api/v1/dashboard/aspirations)
    # -----------------------------------------------------------------------

    @classmethod
    async def list_intake_aspirations(
        cls,
        session: AsyncSession,
        *,
        page: int,
        limit: int,
        search: Optional[str],
        status_verifikasi: Optional[str],
        status: Optional[str],
        urgensi: Optional[str],
        kategori_id: Optional[int],
        unit_tujuan: Optional[str] = None,
        date_from: Optional[date] = None,
        date_to: Optional[date] = None,
        is_publik: Optional[bool] = None,
        sort_by: str = "created_at",
        sort_order: str = "desc",
    ) -> DashboardAspirationListResponse:
        parsed_verif = cls._parse_enum_filter(
            status_verifikasi,
            StatusVerifikasi,
            "INVALID_VERIFICATION_STATUS_FILTER",
            "status_verifikasi",
        )
        parsed_status = cls._parse_enum_filter(
            status,
            StatusAspirasi,
            "INVALID_STATUS_FILTER",
            "status",
        )
        parsed_urgensi = cls._parse_enum_filter(
            urgensi,
            UrgensiAspirasi,
            "INVALID_URGENCY_FILTER",
            "urgensi",
        )
        parsed_unit = await cls._resolve_unit_filter_async(session, unit_tujuan)
        start_dt, end_dt = cls._parse_date_range(date_from, date_to, label="tanggal")
        resolved_sort_by, resolved_sort_order = cls._parse_sort_params(sort_by, sort_order)

        rows, total = await WorkflowRepository.list_aspirations(
            session,
            page=page,
            limit=limit,
            cases_only=False,
            search=search,
            status_verifikasi=parsed_verif,
            status=parsed_status,
            urgensi=parsed_urgensi,
            kategori_id=kategori_id,
            unit_tujuan=parsed_unit,
            date_from=start_dt,
            date_to=end_dt,
            is_publik=is_publik,
            sort_by=resolved_sort_by,
            sort_order=resolved_sort_order,
        )
        return DashboardAspirationListResponse(
            data=[cls._serialize_list_item(r) for r in rows],
            meta=cls._build_pagination_meta(page, limit, total),
        )

    @classmethod
    async def create_manual_aspiration(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        payload: DashboardManualAspirationCreateRequest,
    ) -> DashboardAspirationMutationResponse:
        """Create an internal/manual intake aspiration directly from Commission I dashboard."""
        validate_incident_date(payload.tanggal_kejadian)
        lokasi_id, lokasi_lainnya = await AspirationService.validate_and_resolve_location(
            session,
            lokasi_id=payload.lokasi_id,
            lokasi_lainnya=payload.lokasi_lainnya,
        )

        if payload.is_anonymous:
            mode_identitas = ModeIdentitas.ANONIM
            nama_pelapor = None
            nim_pelapor = None
            fakultas_id = None
            program_studi_id = None
            email_pelapor = (
                validate_student_email(payload.email_pelapor)[0]
                if payload.email_pelapor is not None
                else None
            )
            whatsapp_pelapor = (
                validate_whatsapp(payload.whatsapp_pelapor)
                if payload.whatsapp_pelapor is not None
                else None
            )
        else:
            if not payload.nama_pelapor or len(payload.nama_pelapor) < 2:
                raise ValidationException(
                    message="Nama lengkap pelapor minimal 2 karakter wajib diisi untuk aspirasi non-anonim.",
                    code="VALIDATION_ERROR",
                )
            if not payload.nim_pelapor:
                raise ValidationException(
                    message="NIM pelapor wajib diisi untuk aspirasi non-anonim.",
                    code="VALIDATION_ERROR",
                )
            nim_pelapor = validate_nim(payload.nim_pelapor)
            if not payload.email_pelapor:
                raise ValidationException(
                    message="Email mahasiswa UMS wajib diisi untuk aspirasi non-anonim.",
                    code="INVALID_STUDENT_EMAIL",
                )
            email_pelapor, email_local = validate_student_email(payload.email_pelapor)
            if email_local != nim_pelapor.lower():
                raise ValidationException(
                    message="NIM pada email mahasiswa tidak sesuai dengan NIM yang diinput.",
                    code="EMAIL_NIM_MISMATCH",
                )
            if not payload.whatsapp_pelapor:
                raise ValidationException(
                    message="Nomor WhatsApp aktif wajib diisi untuk aspirasi non-anonim.",
                    code="VALIDATION_ERROR",
                )
            whatsapp_pelapor = validate_whatsapp(payload.whatsapp_pelapor)
            fakultas_id, program_studi_id = await AspirationService.validate_and_resolve_faculty_prodi(
                session,
                fakultas_id=payload.fakultas_id,
                program_studi_id=payload.program_studi_id,
            )
            mode_identitas = ModeIdentitas.TERIDENTIFIKASI
            nama_pelapor = payload.nama_pelapor

        kategori_id: Optional[int] = None
        if payload.kategori_id is not None:
            cat = await WorkflowRepository.get_active_category_by_id(session, payload.kategori_id)
            if cat is None:
                raise NotFoundException(
                    message="Kategori aspirasi tidak ditemukan atau sedang non-aktif.",
                    code="CATEGORY_NOT_FOUND",
                )
            kategori_id = cat.id

        unit_tujuan_id, unit_tujuan = await cls._resolve_active_unit_for_write(
            session,
            payload.unit_tujuan,
        )

        now_utc = datetime.now(timezone.utc)
        is_pre_verified = payload.status_verifikasi == StatusVerifikasi.DITERIMA
        history_note = payload.catatan or (
            "Aspirasi dicatat secara manual melalui dashboard dan langsung diterima Komisi I DPM UMS."
            if is_pre_verified
            else "Aspirasi dicatat secara manual melalui dashboard dan masuk ke antrean verifikasi Komisi I DPM UMS."
        )
        aksi_label = (
            "Pencatatan Manual Aspirasi (Terverifikasi)"
            if is_pre_verified
            else "Pencatatan Manual Aspirasi"
        )

        saved_row: Optional[Aspirasi] = None
        for _ in range(_MAX_CASE_NUMBER_RETRIES):
            candidate_ticket = AspirationService.generate_ticket_code()
            asp_row = Aspirasi(
                kode_pelacakan=candidate_ticket,
                judul=payload.judul,
                isi=payload.isi,
                mode_identitas=mode_identitas,
                is_rahasia=False,
                is_publik=payload.is_publik,
                alasan_pembatasan_publik=payload.alasan_pembatasan_publik,
                nama_pelapor=nama_pelapor,
                nim_pelapor=nim_pelapor,
                email_pelapor=email_pelapor,
                whatsapp_pelapor=whatsapp_pelapor,
                fakultas_id=fakultas_id,
                program_studi_id=program_studi_id,
                lokasi_id=lokasi_id,
                lokasi_lainnya=lokasi_lainnya,
                tanggal_kejadian=payload.tanggal_kejadian,
                kode_akses_hash=None,
                kode_akses_expires_at=None,
                ip_pengirim_hash=None,
                kategori_id=kategori_id,
                unit_tujuan_id=unit_tujuan_id,
                unit_tujuan=unit_tujuan,
                komisi_pengawal=MVP_OPERATIONAL_COMMISSION_LABEL,
                pelapor_id=None,
                status_verifikasi=payload.status_verifikasi,
                status=StatusAspirasi.DITERIMA,
                urgensi=payload.urgensi,
                diverifikasi_oleh_id=actor_ctx.user.id if is_pre_verified else None,
                diverifikasi_pada=now_utc if is_pre_verified else None,
                direspons_pertama_pada=now_utc if is_pre_verified else None,
                catatan_verifikasi=payload.catatan if is_pre_verified else None,
                catatan_terakhir=history_note if payload.tampil_publik else None,
            )
            try:
                async with session.begin_nested():
                    session.add(asp_row)
                    await session.flush()
                    session.add(
                        RiwayatStatus(
                            aspirasi_id=asp_row.id,
                            pengguna_id=actor_ctx.user.id,
                            status=StatusAspirasi.DITERIMA,
                            status_verifikasi=payload.status_verifikasi.value,
                            aksi_label=aksi_label,
                            catatan_publik=history_note,
                            tampil_publik=payload.tampil_publik,
                        )
                    )
                    await session.flush()
                saved_row = asp_row
                break
            except IntegrityError as exc:
                raw = str(getattr(exc, "orig", exc)).lower()
                if "uq_aspirasi_tiket" in raw or "kode_pelacakan" in raw:
                    continue
                raise

        if saved_row is None:
            await session.rollback()
            raise ConflictException(
                message="Gagal menghasilkan nomor tiket unik. Silakan coba kembali.",
                code="TICKET_GENERATION_CONFLICT",
            )

        await session.commit()
        saved_id = int(saved_row.id)
        saved_judul = saved_row.judul
        saved_isi = saved_row.isi

        ml_status = "gagal"
        try:
            pred_row = await ClassificationService.classify_after_submit(
                session,
                aspiration_id=saved_id,
                judul=saved_judul,
                isi=saved_isi,
            )
            ml_status = pred_row.status_inferensi.value
        except Exception as exc:
            try:
                await session.rollback()
            except Exception:
                pass
            ml_status = "gagal"
            logger.error(
                "Post-manual-create ML inference failed (aspiration_id=%s, exc_type=%s)",
                saved_id,
                type(exc).__name__,
            )

        reloaded = await WorkflowRepository.get_aspiration_detail_by_id(session, saved_id)
        assert reloaded is not None
        pred_history = ClassificationService.serialize_prediction_history(reloaded.prediksi_ml_history)
        logger.info(
            "Manual dashboard aspiration created (aspiration_id=%s, status_verifikasi=%s, ml_status=%s, actor_id=%s)",
            reloaded.id,
            reloaded.status_verifikasi.value,
            ml_status,
            actor_ctx.user.id,
        )
        return DashboardAspirationMutationResponse(
            item=cls._serialize_detail_item(reloaded, actor_ctx),
            riwayat_status=cls._serialize_status_history(reloaded.riwayat_status),
            riwayat_penugasan=cls._serialize_assignment_history(reloaded.riwayat_penugasan),
            prediksi_ml_terbaru=pred_history[-1] if pred_history else None,
            ml_status=ml_status,
            message="Aspirasi berhasil dicatat secara manual ke antrean Commission I.",
        )

    @classmethod
    async def get_intake_aspiration_detail(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        aspiration_id: int,
    ) -> DashboardAspirationDetailResponse:
        row = await WorkflowRepository.get_aspiration_detail_by_id(session, aspiration_id)
        if row is None:
            raise NotFoundException(
                message="Aspirasi tidak ditemukan.",
                code="ASPIRATION_NOT_FOUND",
            )
        pred_history = ClassificationService.serialize_prediction_history(row.prediksi_ml_history)
        return DashboardAspirationDetailResponse(
            item=cls._serialize_detail_item(row, actor_ctx),
            riwayat_status=cls._serialize_status_history(row.riwayat_status),
            riwayat_penugasan=cls._serialize_assignment_history(row.riwayat_penugasan),
            prediksi_ml_terbaru=pred_history[-1] if pred_history else None,
            riwayat_prediksi_ml=pred_history,
            riwayat_validasi_klasifikasi=ClassificationService.serialize_validation_history(
                row.riwayat_validasi_klasifikasi
            ),
        )

    @classmethod
    async def verify_or_curate_aspiration(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        aspiration_id: int,
        payload: AspirationVerifyUpdateRequest,
    ) -> DashboardAspirationMutationResponse:
        row = await WorkflowRepository.get_aspiration_detail_by_id(session, aspiration_id)
        if row is None:
            raise NotFoundException(
                message="Aspirasi tidak ditemukan.",
                code="ASPIRATION_NOT_FOUND",
            )

        now_utc = datetime.now(timezone.utc)
        fields = payload.model_fields_set

        # Validate optional manual category against active master data
        if "kategori_id" in fields and payload.kategori_id is not None:
            cat = await WorkflowRepository.get_active_category_by_id(session, payload.kategori_id)
            if cat is None:
                raise NotFoundException(
                    message="Kategori aspirasi tidak ditemukan atau sedang non-aktif.",
                    code="CATEGORY_NOT_FOUND",
                )
            row.kategori_id = cat.id

        if "urgensi" in fields and payload.urgensi is not None:
            row.urgensi = payload.urgensi

        if "unit_tujuan" in fields:
            resolved_uid, resolved_uname = await cls._resolve_active_unit_for_write(
                session,
                payload.unit_tujuan,
            )
            row.unit_tujuan_id = resolved_uid
            row.unit_tujuan = resolved_uname

        aksi_label = "Pembaruan Kurasi Aspirasi"
        history_note = payload.catatan or "Pembaruan kurasi/visibilitas aspirasi oleh Ketua Komisi I."
        tampil_publik = payload.tampil_publik

        if payload.action is not None:
            target_verif, target_status = validate_verification_transition(
                current_verifikasi=row.status_verifikasi,
                current_status=row.status,
                action=payload.action,
            )
            row.status_verifikasi = target_verif
            row.status = target_status
            if row.direspons_pertama_pada is None:
                row.direspons_pertama_pada = now_utc

            if payload.action == VerificationAction.REQUEST_INFO:
                row.catatan_verifikasi = payload.catatan
                if tampil_publik and payload.catatan:
                    row.catatan_terakhir = payload.catatan
                aksi_label = "Butuh Informasi Tambahan"
                history_note = payload.catatan or "Komisi I memerlukan klarifikasi tambahan dari pelapor."
            elif payload.action == VerificationAction.REOPEN_VERIFICATION:
                if payload.catatan:
                    row.catatan_verifikasi = payload.catatan
                    if tampil_publik:
                        row.catatan_terakhir = payload.catatan
                aksi_label = "Ditinjau Ulang untuk Verifikasi"
                history_note = payload.catatan or "Aspirasi dikembalikan ke antrean verifikasi Komisi I."
            elif payload.action == VerificationAction.ACCEPT:
                row.diverifikasi_oleh_id = actor_ctx.user.id
                row.diverifikasi_pada = now_utc
                if payload.catatan:
                    row.catatan_verifikasi = payload.catatan
                    if tampil_publik:
                        row.catatan_terakhir = payload.catatan
                aksi_label = "Verifikasi Diterima"
                history_note = (
                    payload.catatan
                    or "Aspirasi telah diverifikasi dan diterima oleh Komisi I DPM UMS."
                )
            elif payload.action == VerificationAction.REJECT:
                row.diverifikasi_oleh_id = actor_ctx.user.id
                row.diverifikasi_pada = now_utc
                row.alasan_penolakan = payload.alasan_penolakan
                row.catatan_verifikasi = payload.catatan
                if tampil_publik and payload.alasan_penolakan:
                    row.catatan_terakhir = payload.alasan_penolakan
                row.is_publik = False
                aksi_label = "Aspirasi Ditolak"
                history_note = payload.alasan_penolakan or "Aspirasi ditolak pada tahap verifikasi."
        else:
            # Visibility / metadata curation without verification state change
            if payload.is_publik is True and (
                row.status == StatusAspirasi.DITOLAK
                or row.status_verifikasi == StatusVerifikasi.DITOLAK
            ):
                raise ConflictException(
                    message="Aspirasi yang ditolak tidak dapat dipublikasikan ke halaman publik.",
                    code="INVALID_WORKFLOW_TRANSITION",
                )
            tampil_publik = False

        if "is_publik" in fields and payload.is_publik is not None and payload.action != VerificationAction.REJECT:
            row.is_publik = payload.is_publik
        if "alasan_pembatasan_publik" in fields:
            row.alasan_pembatasan_publik = payload.alasan_pembatasan_publik

        session.add(
            RiwayatStatus(
                aspirasi_id=row.id,
                pengguna_id=actor_ctx.user.id,
                status=row.status,
                status_verifikasi=row.status_verifikasi.value,
                aksi_label=aksi_label,
                catatan_publik=history_note,
                tampil_publik=tampil_publik,
            )
        )
        await session.commit()

        reloaded = await WorkflowRepository.get_aspiration_detail_by_id(session, aspiration_id)
        assert reloaded is not None
        logger.info(
            "Aspiration verified/curated (id=%s, verif=%s, status=%s, actor_id=%s)",
            reloaded.id,
            reloaded.status_verifikasi.value,
            reloaded.status.value,
            actor_ctx.user.id,
        )
        return DashboardAspirationMutationResponse(
            item=cls._serialize_detail_item(reloaded, actor_ctx),
            riwayat_status=cls._serialize_status_history(reloaded.riwayat_status),
            riwayat_penugasan=cls._serialize_assignment_history(reloaded.riwayat_penugasan),
            message="Status verifikasi dan kurasi aspirasi berhasil diperbarui.",
        )

    # -----------------------------------------------------------------------
    # 2. Promote Aspiration to Operational Case
    # -----------------------------------------------------------------------

    @classmethod
    async def promote_to_case(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        aspiration_id: int,
        payload: PromoteAspirationRequest,
    ) -> DashboardAspirationMutationResponse:
        locked_id = await WorkflowRepository.lock_aspiration_for_update(session, aspiration_id)
        if locked_id is None:
            raise NotFoundException(
                message="Aspirasi tidak ditemukan.",
                code="ASPIRATION_NOT_FOUND",
            )

        # Read with FOR UPDATE + populate_existing=True so concurrent transactions waiting on the
        # InnoDB row lock never evaluate stale MVCC snapshots or stale SQLAlchemy identity-map state.
        row = await WorkflowRepository.get_aspiration_detail_by_id(
            session,
            aspiration_id,
            for_update=True,
        )
        if row is None:
            raise NotFoundException(
                message="Aspirasi tidak ditemukan.",
                code="ASPIRATION_NOT_FOUND",
            )

        validate_promotion_eligibility(
            current_verifikasi=row.status_verifikasi,
            current_status=row.status,
            nomor_kasus=row.nomor_kasus,
        )

        now_utc = datetime.now(timezone.utc)
        fields = payload.model_fields_set

        category_sla_days: Optional[int] = (
            row.kategori.target_sla_hari if row.kategori is not None else None
        )
        if "kategori_id" in fields and payload.kategori_id is not None:
            cat = await WorkflowRepository.get_active_category_by_id(session, payload.kategori_id)
            if cat is None:
                raise NotFoundException(
                    message="Kategori aspirasi tidak ditemukan atau sedang non-aktif.",
                    code="CATEGORY_NOT_FOUND",
                )
            row.kategori_id = cat.id
            category_sla_days = cat.target_sla_hari

        if "urgensi" in fields and payload.urgensi is not None:
            row.urgensi = payload.urgensi

        if "unit_tujuan" in fields:
            resolved_uid, resolved_uname = await cls._resolve_active_unit_for_write(
                session,
                payload.unit_tujuan,
            )
            row.unit_tujuan_id = resolved_uid
            row.unit_tujuan = resolved_uname

        pic_user: Optional[Pengguna] = None
        if payload.penanggung_jawab_id is not None:
            pic_user, _ = await cls._resolve_valid_pic(session, payload.penanggung_jawab_id)

        if "is_publik" in fields and payload.is_publik is not None:
            row.is_publik = payload.is_publik
        if "alasan_pembatasan_publik" in fields:
            row.alasan_pembatasan_publik = payload.alasan_pembatasan_publik

        row.status_verifikasi = StatusVerifikasi.DITERUSKAN_KASUS
        row.status = StatusAspirasi.DITINJAU
        if row.komisi_pengawal is None:
            row.komisi_pengawal = MVP_OPERATIONAL_COMMISSION_LABEL
        row.dipromosikan_oleh_id = actor_ctx.user.id
        row.dipromosikan_pada = now_utc
        if row.diverifikasi_pada is None:
            row.diverifikasi_oleh_id = actor_ctx.user.id
            row.diverifikasi_pada = now_utc
        if row.direspons_pertama_pada is None:
            row.direspons_pertama_pada = now_utc

        row.tenggat_sla = compute_sla_deadline(
            started_at_utc=now_utc,
            explicit_sla_days=payload.tenggat_sla_hari,
            category_sla_days=category_sla_days,
        )

        promotion_note = (
            payload.catatan
            or "Aspirasi dipromosikan menjadi kasus operasional dan masuk tahap penelaahan Komisi I DPM UMS."
        )
        if payload.tampil_publik:
            row.catatan_terakhir = promotion_note

        if pic_user is not None:
            row.penanggung_jawab_id = pic_user.id

        # Concurrency-safe unique nomor_kasus generation via SAVEPOINT retry
        assigned_case_number: Optional[str] = None
        for _ in range(_MAX_CASE_NUMBER_RETRIES):
            candidate = cls.generate_case_number(now_utc=now_utc)
            row.nomor_kasus = candidate
            try:
                async with session.begin_nested():
                    await session.flush()
                assigned_case_number = candidate
                break
            except IntegrityError as exc:
                raw = str(getattr(exc, "orig", exc)).lower()
                if "uq_aspirasi_nomor_kasus" in raw or "nomor_kasus" in raw:
                    continue
                raise

        if assigned_case_number is None:
            await session.rollback()
            raise ConflictException(
                message="Gagal menghasilkan nomor kasus unik. Silakan coba kembali.",
                code="CASE_NUMBER_GENERATION_FAILED",
            )

        session.add(
            RiwayatStatus(
                aspirasi_id=row.id,
                pengguna_id=actor_ctx.user.id,
                status=StatusAspirasi.DITINJAU,
                status_verifikasi=StatusVerifikasi.DITERUSKAN_KASUS.value,
                aksi_label="Dipromosikan ke Kasus Operasional",
                catatan_publik=promotion_note,
                tampil_publik=payload.tampil_publik,
            )
        )

        if pic_user is not None:
            session.add(
                RiwayatPenugasan(
                    aspirasi_id=row.id,
                    pic_sebelumnya_id=None,
                    pic_baru_id=pic_user.id,
                    ditugaskan_oleh_id=actor_ctx.user.id,
                    tenggat_tugas=payload.tenggat_tugas,
                    catatan=payload.catatan_penugasan,
                )
            )

        await session.commit()

        reloaded = await WorkflowRepository.get_case_detail_by_id(session, aspiration_id)
        assert reloaded is not None
        logger.info(
            "Aspiration promoted to case (id=%s, nomor_kasus=%s, pic_id=%s, actor_id=%s)",
            reloaded.id,
            reloaded.nomor_kasus,
            reloaded.penanggung_jawab_id,
            actor_ctx.user.id,
        )
        return DashboardAspirationMutationResponse(
            item=cls._serialize_detail_item(reloaded, actor_ctx),
            riwayat_status=cls._serialize_status_history(reloaded.riwayat_status),
            riwayat_penugasan=cls._serialize_assignment_history(reloaded.riwayat_penugasan),
            message="Aspirasi berhasil dipromosikan menjadi kasus operasional.",
        )

    # -----------------------------------------------------------------------
    # 3. Operational Cases List, Detail, PIC Assignment, Progress & History
    # -----------------------------------------------------------------------

    @classmethod
    async def list_cases(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        page: int,
        limit: int,
        search: Optional[str],
        status: Optional[str],
        urgensi: Optional[str],
        kategori_id: Optional[int],
        unit_tujuan: Optional[str] = None,
        dieskalasi: Optional[bool] = None,
        penanggung_jawab_id: Optional[int] = None,
        unassigned_only: bool = False,
        sla_from: Optional[date] = None,
        sla_to: Optional[date] = None,
        overdue: Optional[bool] = None,
        sort_by: str = "created_at",
        sort_order: str = "desc",
    ) -> DashboardAspirationListResponse:
        # Enforce server-side BOLA scoping for anggota (without aspiration.view)
        has_all_view = actor_ctx.has_permission(PermissionCode.ASPIRATION_VIEW)
        scoped_pic_id = penanggung_jawab_id
        scoped_unassigned = unassigned_only

        if not has_all_view:
            RbacService.ensure_permissions(actor_ctx, (PermissionCode.CASE_VIEW_OWN,))
            if unassigned_only or (
                penanggung_jawab_id is not None and penanggung_jawab_id != actor_ctx.user.id
            ):
                raise ForbiddenException(
                    message="Akses ditolak. Anda hanya dapat melihat kasus yang ditugaskan kepada Anda.",
                    code="FORBIDDEN_CASE_OWNER",
                )
            scoped_pic_id = actor_ctx.user.id
            scoped_unassigned = False

        parsed_status = cls._parse_enum_filter(
            status,
            StatusAspirasi,
            "INVALID_STATUS_FILTER",
            "status",
        )
        parsed_urgensi = cls._parse_enum_filter(
            urgensi,
            UrgensiAspirasi,
            "INVALID_URGENCY_FILTER",
            "urgensi",
        )
        parsed_unit = await cls._resolve_unit_filter_async(session, unit_tujuan)
        sla_start_dt, sla_end_dt = cls._parse_date_range(sla_from, sla_to, label="tenggat_sla")
        resolved_sort_by, resolved_sort_order = cls._parse_sort_params(sort_by, sort_order)

        rows, total = await WorkflowRepository.list_aspirations(
            session,
            page=page,
            limit=limit,
            cases_only=True,
            search=search,
            status=parsed_status,
            urgensi=parsed_urgensi,
            kategori_id=kategori_id,
            unit_tujuan=parsed_unit,
            sla_from=sla_start_dt,
            sla_to=sla_end_dt,
            overdue=overdue,
            dieskalasi=dieskalasi,
            penanggung_jawab_id=scoped_pic_id,
            unassigned_only=scoped_unassigned,
            sort_by=resolved_sort_by,
            sort_order=resolved_sort_order,
        )
        return DashboardAspirationListResponse(
            data=[cls._serialize_list_item(r) for r in rows],
            meta=cls._build_pagination_meta(page, limit, total),
        )

    @classmethod
    async def get_case_detail(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        case_id: int,
    ) -> DashboardAspirationDetailResponse:
        row = await WorkflowRepository.get_case_detail_by_id(session, case_id)
        if row is None:
            raise NotFoundException(
                message="Kasus operasional tidak ditemukan.",
                code="CASE_NOT_FOUND",
            )
        RbacService.ensure_case_access(
            actor_ctx,
            assignee_id=row.penanggung_jawab_id,
            require_update=False,
        )
        pred_history = ClassificationService.serialize_prediction_history(row.prediksi_ml_history)
        return DashboardAspirationDetailResponse(
            item=cls._serialize_detail_item(row, actor_ctx),
            riwayat_status=cls._serialize_status_history(row.riwayat_status),
            riwayat_penugasan=cls._serialize_assignment_history(row.riwayat_penugasan),
            prediksi_ml_terbaru=pred_history[-1] if pred_history else None,
            riwayat_prediksi_ml=pred_history,
            riwayat_validasi_klasifikasi=ClassificationService.serialize_validation_history(
                row.riwayat_validasi_klasifikasi
            ),
        )

    @classmethod
    async def get_case_history(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        case_id: int,
    ) -> CaseHistoryResponse:
        row = await WorkflowRepository.get_case_detail_by_id(session, case_id)
        if row is None:
            raise NotFoundException(
                message="Kasus operasional tidak ditemukan.",
                code="CASE_NOT_FOUND",
            )
        RbacService.ensure_case_access(
            actor_ctx,
            assignee_id=row.penanggung_jawab_id,
            require_update=False,
        )
        assert row.nomor_kasus is not None
        return CaseHistoryResponse(
            aspiration_id=row.id,
            kode_pelacakan=row.kode_pelacakan,
            nomor_kasus=row.nomor_kasus,
            riwayat_status=cls._serialize_status_history(row.riwayat_status),
            riwayat_penugasan=cls._serialize_assignment_history(row.riwayat_penugasan),
            timeline=cls._build_unified_timeline(row.riwayat_status, row.riwayat_penugasan),
        )

    @staticmethod
    async def resolve_attachment_download(
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        attachment_id: int,
    ) -> ResolvedAttachmentDownload:
        """Authorize access (coordinator or owning case PIC) and resolve safe file path."""
        attachment = await WorkflowRepository.get_attachment_with_aspiration_by_id(
            session,
            attachment_id,
        )
        if attachment is None or attachment.aspirasi is None:
            raise NotFoundException(
                message="Lampiran tidak ditemukan.",
                code="ATTACHMENT_NOT_FOUND",
            )

        asp = attachment.aspirasi
        if not actor_ctx.has_permission(PermissionCode.ASPIRATION_VIEW):
            if (
                asp.status_verifikasi != StatusVerifikasi.DITERUSKAN_KASUS
                or asp.nomor_kasus is None
            ):
                raise ForbiddenException(
                    message="Akses ditolak. Anda hanya dapat mengakses lampiran kasus yang ditugaskan kepada Anda.",
                    code="FORBIDDEN_CASE_OWNER",
                )
            RbacService.ensure_case_access(
                actor_ctx,
                assignee_id=asp.penanggung_jawab_id,
                require_update=False,
            )

        base_dir = settings.UPLOAD_DIR.resolve()
        target_path = (base_dir / (attachment.storage_key or "")).resolve()
        if not target_path.is_relative_to(base_dir) or target_path == base_dir:
            logger.warning(
                "Rejected invalid attachment path resolution (attachment_id=%s, actor_id=%s)",
                attachment.id,
                actor_ctx.user.id,
            )
            raise BadRequestException(
                message="Lokasi penyimpanan lampiran tidak valid.",
                code="INVALID_ATTACHMENT_PATH",
            )

        if not target_path.is_file():
            logger.warning(
                "Private attachment file missing on disk (attachment_id=%s, aspiration_id=%s)",
                attachment.id,
                asp.id,
            )
            raise NotFoundException(
                message="Berkas fisik lampiran tidak ditemukan.",
                code="ATTACHMENT_FILE_NOT_FOUND",
            )

        logger.info(
            "Private attachment authorized for download (attachment_id=%s, aspiration_id=%s, actor_id=%s)",
            attachment.id,
            asp.id,
            actor_ctx.user.id,
        )
        return ResolvedAttachmentDownload(
            file_path=target_path,
            filename=attachment.nama_file,
            media_type=attachment.mime_type,
        )

    @classmethod
    async def assign_case_pic(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        case_id: int,
        payload: AssignCasePicRequest,
    ) -> AssignCasePicResponse:
        row = await WorkflowRepository.get_case_detail_by_id(session, case_id)
        if row is None:
            # Distinguish unpromoted aspiration vs missing ID cleanly
            raw_asp = await WorkflowRepository.get_aspiration_detail_by_id(session, case_id)
            if raw_asp is not None:
                raise ConflictException(
                    message="Aspirasi belum dipromosikan menjadi kasus operasional sebelum penetapan PIC.",
                    code="CASE_NOT_PROMOTED",
                )
            raise NotFoundException(
                message="Kasus operasional tidak ditemukan.",
                code="CASE_NOT_FOUND",
            )

        if row.status in {StatusAspirasi.SELESAI, StatusAspirasi.DITOLAK}:
            raise ConflictException(
                message=(
                    f"Kasus berstatus '{row.status.value}' tidak dapat diubah penugasan PIC-nya."
                ),
                code="INVALID_WORKFLOW_TRANSITION",
            )

        if row.penanggung_jawab_id == payload.penanggung_jawab_id:
            raise ConflictException(
                message="Pengurus tersebut sudah menjadi PIC aktif untuk kasus ini.",
                code="PIC_ALREADY_ASSIGNED",
            )

        pic_user, advisory = await cls._resolve_valid_pic(session, payload.penanggung_jawab_id)
        previous_pic_id = row.penanggung_jawab_id
        is_reassignment = previous_pic_id is not None

        row.penanggung_jawab_id = pic_user.id
        now_utc = datetime.now(timezone.utc)
        if row.direspons_pertama_pada is None:
            row.direspons_pertama_pada = now_utc

        assignment_row = RiwayatPenugasan(
            aspirasi_id=row.id,
            pic_sebelumnya_id=previous_pic_id,
            pic_baru_id=pic_user.id,
            ditugaskan_oleh_id=actor_ctx.user.id,
            tenggat_tugas=payload.tenggat_tugas,
            catatan=payload.catatan,
        )
        session.add(assignment_row)

        aksi_label = "Pengalihan PIC Kasus" if is_reassignment else "Penugasan PIC Kasus"
        history_note = (
            payload.catatan
            or (
                "Penanganan kasus dialihkan ke penanggung jawab baru oleh Ketua Komisi I."
                if is_reassignment
                else "Penanggung jawab tindak lanjut kasus telah ditetapkan oleh Ketua Komisi I."
            )
        )
        session.add(
            RiwayatStatus(
                aspirasi_id=row.id,
                pengguna_id=actor_ctx.user.id,
                status=row.status,
                status_verifikasi=row.status_verifikasi.value,
                aksi_label=aksi_label,
                catatan_publik=history_note,
                tampil_publik=payload.tampil_publik,
            )
        )
        await session.flush()
        assignment_id = int(assignment_row.id)
        await session.commit()

        reloaded = await WorkflowRepository.get_case_detail_by_id(session, case_id)
        assert reloaded is not None
        assignments = cls._serialize_assignment_history(reloaded.riwayat_penugasan)
        created_assignment = next(a for a in assignments if a.id == assignment_id)

        logger.info(
            "Case PIC assigned (case_id=%s, prev_pic=%s, new_pic=%s, actor_id=%s)",
            reloaded.id,
            previous_pic_id,
            pic_user.id,
            actor_ctx.user.id,
        )
        return AssignCasePicResponse(
            item=cls._serialize_detail_item(reloaded, actor_ctx),
            assignment=created_assignment,
            workload_advisory=advisory,
            message=(
                "PIC kasus berhasil dialihkan."
                if is_reassignment
                else "PIC kasus berhasil ditetapkan."
            ),
        )

    @classmethod
    async def update_case(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        case_id: int,
        payload: UpdateCaseRequest,
    ) -> DashboardAspirationMutationResponse:
        row = await WorkflowRepository.get_case_detail_by_id(session, case_id)
        if row is None:
            raise NotFoundException(
                message="Kasus operasional tidak ditemukan.",
                code="CASE_NOT_FOUND",
            )

        fields = payload.model_fields_set
        is_closing = payload.status == StatusAspirasi.SELESAI
        is_reopening_attempt = (
            row.status == StatusAspirasi.SELESAI and payload.status is not None
        )
        requires_resolve = bool(
            is_closing
            or is_reopening_attempt
            or "urgensi" in fields
            or "dieskalasi" in fields
            or "tujuan_eskalasi" in fields
            or "kategori_id" in fields
            or "unit_tujuan" in fields
            or "is_publik" in fields
            or "alasan_pembatasan_publik" in fields
        )

        # 1. Enforce object-level ownership (BOLA) for anggota & update access
        RbacService.ensure_case_access(
            actor_ctx,
            assignee_id=row.penanggung_jawab_id,
            require_update=True,
        )
        # 2. Enforce least-privilege permission boundary
        if requires_resolve:
            RbacService.ensure_permissions(actor_ctx, (PermissionCode.ASPIRATION_RESOLVE,))
        else:
            RbacService.ensure_permissions(actor_ctx, (PermissionCode.ASPIRATION_UPDATE,))

        now_utc = datetime.now(timezone.utc)
        is_reopen = False
        visibility_only_update = (
            payload.status is None
            and (fields - {"is_publik", "alasan_pembatasan_publik", "tampil_publik"}) == set()
        )

        # Guard mutations on closed cases unless explicitly re-opening or updating visibility
        if row.status == StatusAspirasi.SELESAI and payload.status is None and not visibility_only_update:
            raise ConflictException(
                message=(
                    "Kasus sudah berstatus Selesai. Buka kembali kasus terlebih dahulu "
                    "sebelum mencatat tindak lanjut baru."
                ),
                code="INVALID_WORKFLOW_TRANSITION",
            )

        if payload.status is not None:
            is_reopen = validate_case_status_transition(
                current_status=row.status,
                target_status=payload.status,
            )
            if is_reopen and (not payload.catatan or len(payload.catatan) < 10):
                raise ValidationException(
                    message="Alasan pembukaan kembali kasus minimal 10 karakter wajib diisi pada field catatan.",
                    code="REOPEN_REASON_REQUIRED",
                )

        if "kategori_id" in fields and payload.kategori_id is not None:
            cat = await WorkflowRepository.get_active_category_by_id(session, payload.kategori_id)
            if cat is None:
                raise NotFoundException(
                    message="Kategori aspirasi tidak ditemukan atau sedang non-aktif.",
                    code="CATEGORY_NOT_FOUND",
                )
            row.kategori_id = cat.id

        if "urgensi" in fields and payload.urgensi is not None:
            row.urgensi = payload.urgensi
        if "unit_tujuan" in fields:
            resolved_uid, resolved_uname = await cls._resolve_active_unit_for_write(
                session,
                payload.unit_tujuan,
            )
            row.unit_tujuan_id = resolved_uid
            row.unit_tujuan = resolved_uname
        if "dieskalasi" in fields and payload.dieskalasi is not None:
            row.dieskalasi = payload.dieskalasi
            if payload.dieskalasi is False and "tujuan_eskalasi" not in fields:
                row.tujuan_eskalasi = None
        if "tujuan_eskalasi" in fields:
            row.tujuan_eskalasi = payload.tujuan_eskalasi
        if "is_publik" in fields and payload.is_publik is not None:
            row.is_publik = payload.is_publik
        if "alasan_pembatasan_publik" in fields:
            row.alasan_pembatasan_publik = payload.alasan_pembatasan_publik

        if row.direspons_pertama_pada is None:
            row.direspons_pertama_pada = now_utc

        aksi_label = payload.aksi_label
        tampil_publik = payload.tampil_publik
        history_note = payload.catatan

        if payload.status is not None:
            row.status = payload.status
            if payload.status == StatusAspirasi.SELESAI:
                row.hasil_akhir = payload.hasil_akhir
                row.selesai_pada = now_utc
                if row.kode_akses_hash is not None:
                    row.kode_akses_expires_at = now_utc + timedelta(
                        days=settings.ACCESS_CODE_GRACE_DAYS
                    )
                aksi_label = aksi_label or "Kasus Diselesaikan"
                history_note = history_note or payload.hasil_akhir
            elif is_reopen:
                row.selesai_pada = None
                row.kode_akses_expires_at = None
                aksi_label = aksi_label or "Kasus Dibuka Kembali"
            elif payload.status == StatusAspirasi.DITINDAKLANJUTI:
                aksi_label = aksi_label or "Tindak Lanjut Advokasi"
                history_note = history_note or "Kasus sedang ditindaklanjuti oleh tim Komisi I DPM UMS."
            elif payload.status == StatusAspirasi.MENUNGGU_TANGGAPAN:
                aksi_label = aksi_label or "Menunggu Tanggapan Unit Terkait"
                history_note = history_note or "Menunggu tanggapan atau tindak lanjut dari unit terkait."
        elif "dieskalasi" in fields and payload.dieskalasi is True:
            aksi_label = aksi_label or "Eskalasi Kasus"
            history_note = history_note or f"Kasus dieskalasi ke {row.tujuan_eskalasi}."
        elif visibility_only_update:
            aksi_label = aksi_label or "Pembaruan Visibilitas Publik"
            history_note = history_note or "Status publikasi kasus diperbarui oleh Ketua Komisi I."
            tampil_publik = False
        else:
            aksi_label = aksi_label or "Catatan Tindak Lanjut"
            history_note = history_note or "Pembaruan progres penanganan kasus."

        if history_note and tampil_publik:
            row.catatan_terakhir = history_note

        session.add(
            RiwayatStatus(
                aspirasi_id=row.id,
                pengguna_id=actor_ctx.user.id,
                status=row.status,
                status_verifikasi=row.status_verifikasi.value,
                aksi_label=aksi_label,
                catatan_publik=history_note or "Pembaruan status kasus.",
                tampil_publik=tampil_publik,
            )
        )
        await session.commit()

        reloaded = await WorkflowRepository.get_case_detail_by_id(session, case_id)
        assert reloaded is not None
        logger.info(
            "Case updated (case_id=%s, status=%s, actor_id=%s, role=%s)",
            reloaded.id,
            reloaded.status.value,
            actor_ctx.user.id,
            actor_ctx.role_code,
        )
        return DashboardAspirationMutationResponse(
            item=cls._serialize_detail_item(reloaded, actor_ctx),
            riwayat_status=cls._serialize_status_history(reloaded.riwayat_status),
            riwayat_penugasan=cls._serialize_assignment_history(reloaded.riwayat_penugasan),
            message="Pembaruan kasus operasional berhasil disimpan.",
        )
