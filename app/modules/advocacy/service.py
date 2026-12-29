"""Business logic layer for Commission I Advocacy Management (Audiensi, Bank Isu & Agenda Parlemen)."""

from datetime import date, datetime, time, timezone
import math
import secrets
from typing import Any, Dict, List, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    BadRequestException,
    ConflictException,
    NotFoundException,
    ValidationException,
)
from app.core.logging import get_logger
from app.core.response import build_pagination_meta
from app.modules.advocacy.models import (
    AgendaParlemen,
    Audiensi,
    RekomendasiIsu,
    StatusAgendaParlemen,
    StatusAudiensi,
    StatusRekomendasiIsu,
)
from app.modules.advocacy.repository import AdvocacyRepository
from app.modules.advocacy.schemas import (
    AgendaCreateRequest,
    AgendaItem,
    AgendaListResponse,
    AgendaMutationResponse,
    AgendaUpdateRequest,
    AudienceCreateRequest,
    AudienceItem,
    AudienceLeaderSummary,
    AudienceListResponse,
    AudienceMutationResponse,
    AudienceUpdateRequest,
    IssueAuthorSummary,
    IssueCategorySummary,
    IssueClusterItem,
    IssueClusterRecommendationRef,
    IssueCreateRequest,
    IssueItem,
    IssueListResponse,
    IssueMappingResponse,
    IssueMappingSummary,
    IssueMutationResponse,
    IssueUpdateRequest,
    LinkedAspirationSummary,
)
from app.modules.aspirations.models import UrgensiAspirasi
from app.modules.classification.services.classification_service import ClassificationService
from app.modules.dashboard.service import DashboardService
from app.modules.rbac.constants import is_commission_in_mvp_scope
from app.modules.master.query_helpers import TargetUnitFilterSpec
from app.modules.rbac.service import AuthorizationContext
from app.modules.users.models import Pengguna, PeranPengguna
from app.modules.workflow.service import WorkflowService

logger = get_logger(__name__)

_ALLOWED_AUDIENCE_LEADER_ROLES = frozenset(
    {PeranPengguna.KOORDINATOR, PeranPengguna.ANGGOTA}
)
_REDACTED_SECRET_TITLE = "[Disensor — Kasus Rahasia]"


class AdvocacyService:
    """Service layer enforcing business rules for Commission I Advocacy operations."""

    @staticmethod
    async def _resolve_active_unit_for_write(
        session: AsyncSession,
        raw_unit: str,
    ) -> tuple[int, str]:
        """Resolve an active DB target unit and map validation errors to HTTP 400 INVALID_TARGET_UNIT."""
        try:
            unit = await ClassificationService.resolve_active_target_unit(session, raw_unit)
        except ValidationException as exc:
            raise BadRequestException(message=exc.message, code="INVALID_TARGET_UNIT") from exc
        if unit is None:
            raise BadRequestException(
                message="Unit tujuan tidak boleh kosong.",
                code="INVALID_TARGET_UNIT",
            )
        return int(unit.id), unit.nama

    @staticmethod
    async def _resolve_filter_unit_spec(
        session: AsyncSession,
        raw_unit: Optional[str],
    ) -> Optional[TargetUnitFilterSpec]:
        if raw_unit is None:
            return None
        try:
            return await ClassificationService.resolve_filter_target_unit_spec(
                session,
                raw_unit,
            )
        except ValidationException as exc:
            raise BadRequestException(message=exc.message, code="INVALID_TARGET_UNIT") from exc

    @staticmethod
    def resolve_waktu_label(
        *,
        waktu_label: Optional[str],
        waktu_mulai: Optional[time],
        waktu_selesai: Optional[time],
    ) -> Optional[str]:
        """Validate `waktu_label` vs (`waktu_mulai`, `waktu_selesai`) and format to `HH:MM - HH:MM WIB`."""
        cleaned_label = waktu_label.strip() if (waktu_label is not None and waktu_label.strip()) else None
        has_start = waktu_mulai is not None
        has_end = waktu_selesai is not None

        if cleaned_label is not None and (has_start or has_end):
            raise BadRequestException(
                message="Gunakan waktu_label ATAU pasangan waktu_mulai & waktu_selesai, jangan digabungkan.",
                code="INVALID_TIME_INPUT",
            )
        if has_start != has_end:
            raise BadRequestException(
                message="waktu_mulai dan waktu_selesai wajib diisi berpasangan.",
                code="INVALID_TIME_INPUT",
            )
        if waktu_mulai is not None and waktu_selesai is not None:
            if waktu_mulai >= waktu_selesai:
                raise BadRequestException(
                    message="waktu_mulai harus lebih awal daripada waktu_selesai.",
                    code="INVALID_TIME_RANGE",
                )
            return f"{waktu_mulai.strftime('%H:%M')} - {waktu_selesai.strftime('%H:%M')} WIB"
        return cleaned_label

    @staticmethod
    async def _resolve_valid_pimpinan(
        session: AsyncSession,
        pimpinan_id: int,
    ) -> Pengguna:
        user = await AdvocacyRepository.get_user_by_id(session, pimpinan_id)
        if user is None:
            raise NotFoundException(
                message="Pimpinan audiensi tidak ditemukan.",
                code="USER_NOT_FOUND",
            )
        if not user.status_aktif:
            raise BadRequestException(
                message="Pimpinan audiensi berstatus nonaktif dan tidak dapat ditugaskan.",
                code="INVALID_AUDIENCE_LEADER",
            )
        if user.peran not in _ALLOWED_AUDIENCE_LEADER_ROLES:
            raise BadRequestException(
                message="Pimpinan audiensi harus merupakan pengurus aktif Komisi I (koordinator atau anggota).",
                code="INVALID_AUDIENCE_LEADER",
            )
        profile = (
            user.profil_pengurus
            if (user.profil_pengurus is not None and user.profil_pengurus.deleted_at is None)
            else None
        )
        if profile is not None and not is_commission_in_mvp_scope(profile.komisi):
            raise BadRequestException(
                message="Pimpinan audiensi di luar ruang lingkup operasional Komisi I pada tahap MVP tidak dapat ditugaskan.",
                code="INVALID_AUDIENCE_LEADER",
            )
        return user

    @staticmethod
    def _serialize_audience(row: Audiensi) -> AudienceItem:
        pimpinan_dto = (
            AudienceLeaderSummary(
                id=int(row.pimpinan.id),
                nama=row.pimpinan.nama,
                role=(
                    row.pimpinan.peran.value
                    if hasattr(row.pimpinan.peran, "value")
                    else str(row.pimpinan.peran)
                ),
            )
            if row.pimpinan is not None and row.pimpinan.deleted_at is None
            else None
        )

        linked: List[LinkedAspirationSummary] = []
        active_links = [
            link
            for link in (row.aspirasi_links or [])
            if link.aspirasi is not None and link.aspirasi.deleted_at is None
        ]
        active_links.sort(key=lambda lk: lk.aspirasi_id)
        for link in active_links:
            asp = link.aspirasi
            safe_title = _REDACTED_SECRET_TITLE if asp.is_rahasia else asp.judul
            linked.append(
                LinkedAspirationSummary(
                    id=int(asp.id),
                    kode_pelacakan=asp.kode_pelacakan,
                    nomor_kasus=asp.nomor_kasus,
                    judul=safe_title,
                    status=asp.status.value if hasattr(asp.status, "value") else str(asp.status),
                    urgensi=asp.urgensi.value if hasattr(asp.urgensi, "value") else str(asp.urgensi),
                )
            )

        return AudienceItem(
            id=int(row.id),
            judul=row.judul,
            tanggal=row.tanggal,
            waktu_label=row.waktu_label,
            lokasi=row.lokasi,
            unit_tujuan=row.unit_tujuan,
            pimpinan=pimpinan_dto,
            status=row.status.value if hasattr(row.status, "value") else str(row.status),
            ringkasan=row.ringkasan,
            hasil=row.hasil,
            linked_aspirations=linked,
            linked_aspirations_count=len(linked),
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _validate_non_negative_ids(ids: List[int]) -> None:
        if any(int(i) < 1 for i in ids):
            raise BadRequestException(
                message="Seluruh aspirasi_ids harus berupa ID positif (>= 1).",
                code="INVALID_ASPIRATION_ID",
            )

    @classmethod
    async def list_audiences(
        cls,
        session: AsyncSession,
        *,
        search: Optional[str] = None,
        status: Optional[str] = None,
        unit_tujuan: Optional[str] = None,
        date_from: Optional[date] = None,
        date_to: Optional[date] = None,
        page: int = 1,
        limit: int = 10,
    ) -> AudienceListResponse:
        parsed_status = WorkflowService._parse_enum_filter(
            status, StatusAudiensi, "INVALID_AUDIENCE_STATUS_FILTER", "status"
        )
        parsed_unit = await cls._resolve_filter_unit_spec(session, unit_tujuan)
        WorkflowService._parse_date_range(date_from, date_to, label="tanggal audiensi")

        rows, total_items = await AdvocacyRepository.list_audiences(
            session,
            search=search,
            status=parsed_status,
            unit_tujuan=parsed_unit,
            date_from=date_from,
            date_to=date_to,
            page=page,
            limit=limit,
        )
        return AudienceListResponse(
            data=[cls._serialize_audience(r) for r in rows],
            meta=build_pagination_meta(page, limit, total_items),
        )

    @classmethod
    async def get_audience_detail(
        cls,
        session: AsyncSession,
        *,
        audience_id: int,
    ) -> AudienceItem:
        row = await AdvocacyRepository.get_audience_by_id(session, audience_id)
        if row is None:
            raise NotFoundException(
                message="Log audiensi tidak ditemukan.",
                code="AUDIENCE_NOT_FOUND",
            )
        return cls._serialize_audience(row)

    @classmethod
    async def create_audience(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        payload: AudienceCreateRequest,
    ) -> AudienceMutationResponse:
        actor_id = int(actor_ctx.user.id)
        cls._validate_non_negative_ids(payload.aspirasi_ids)

        unit_id, canonical_unit = await cls._resolve_active_unit_for_write(
            session,
            payload.unit_tujuan,
        )

        resolved_waktu = cls.resolve_waktu_label(
            waktu_label=payload.waktu_label,
            waktu_mulai=payload.waktu_mulai,
            waktu_selesai=payload.waktu_selesai,
        )

        if payload.pimpinan_id is not None:
            await cls._resolve_valid_pimpinan(session, payload.pimpinan_id)

        resolved_asp_ids = await AdvocacyRepository.resolve_aspirations_for_links(
            session,
            aspirasi_ids=payload.aspirasi_ids,
            ticket_codes=payload.related_ticket_codes,
        )

        audience = AdvocacyRepository.create_audience(
            session,
            judul=payload.judul.strip(),
            tanggal=payload.tanggal,
            waktu_label=resolved_waktu,
            lokasi=payload.lokasi.strip() if (payload.lokasi and payload.lokasi.strip()) else None,
            unit_tujuan_id=unit_id,
            unit_tujuan=canonical_unit,
            pimpinan_id=payload.pimpinan_id,
            status=payload.status,
            ringkasan=payload.ringkasan.strip() if (payload.ringkasan and payload.ringkasan.strip()) else None,
            hasil=payload.hasil.strip() if (payload.hasil and payload.hasil.strip()) else None,
        )
        await session.flush()

        if resolved_asp_ids:
            await AdvocacyRepository.sync_audience_aspirations(
                session,
                audience_id=int(audience.id),
                target_aspiration_ids=resolved_asp_ids,
            )

        audience_id = int(audience.id)
        await session.commit()

        session.expire_all()
        fresh = await AdvocacyRepository.get_audience_by_id(session, audience_id)
        assert fresh is not None
        logger.info(
            "Audience created (audience_id=%s, status=%s, unit=%s, linked=%s, actor_id=%s)",
            audience_id,
            fresh.status.value,
            fresh.unit_tujuan,
            len(resolved_asp_ids),
            actor_id,
        )
        return AudienceMutationResponse(
            message="Log audiensi kampus berhasil dicatat.",
            audience=cls._serialize_audience(fresh),
        )

    @classmethod
    async def update_audience(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        audience_id: int,
        payload: AudienceUpdateRequest,
    ) -> AudienceMutationResponse:
        actor_id = int(actor_ctx.user.id)
        fields = payload.model_fields_set

        row = await AdvocacyRepository.get_audience_by_id(session, audience_id)
        if row is None:
            raise NotFoundException(
                message="Log audiensi tidak ditemukan.",
                code="AUDIENCE_NOT_FOUND",
            )

        if "judul" in fields:
            if payload.judul is None or not payload.judul.strip():
                raise BadRequestException(
                    message="Judul audiensi tidak boleh kosong.",
                    code="INVALID_AUDIENCE_TITLE",
                )
            row.judul = payload.judul.strip()

        if "tanggal" in fields:
            if payload.tanggal is None:
                raise BadRequestException(
                    message="Tanggal audiensi tidak boleh dikosongkan.",
                    code="INVALID_AUDIENCE_DATE",
                )
            row.tanggal = payload.tanggal

        if any(k in fields for k in ("waktu_label", "waktu_mulai", "waktu_selesai")):
            row.waktu_label = cls.resolve_waktu_label(
                waktu_label=payload.waktu_label,
                waktu_mulai=payload.waktu_mulai,
                waktu_selesai=payload.waktu_selesai,
            )

        if "lokasi" in fields:
            row.lokasi = payload.lokasi.strip() if (payload.lokasi and payload.lokasi.strip()) else None

        if "unit_tujuan" in fields:
            if payload.unit_tujuan is None:
                raise BadRequestException(
                    message="Unit tujuan tidak boleh dikosongkan.",
                    code="INVALID_TARGET_UNIT",
                )
            unit_id, canonical_unit = await cls._resolve_active_unit_for_write(
                session,
                payload.unit_tujuan,
            )
            row.unit_tujuan_id = unit_id
            row.unit_tujuan = canonical_unit

        if "pimpinan_id" in fields:
            if payload.pimpinan_id is not None:
                await cls._resolve_valid_pimpinan(session, payload.pimpinan_id)
            row.pimpinan_id = payload.pimpinan_id

        if "status" in fields and payload.status is not None:
            row.status = payload.status

        if "ringkasan" in fields:
            row.ringkasan = (
                payload.ringkasan.strip()
                if (payload.ringkasan and payload.ringkasan.strip())
                else None
            )

        if "hasil" in fields:
            row.hasil = (
                payload.hasil.strip()
                if (payload.hasil and payload.hasil.strip())
                else None
            )

        if "aspirasi_ids" in fields or "related_ticket_codes" in fields:
            req_ids = payload.aspirasi_ids or []
            req_codes = payload.related_ticket_codes or []
            cls._validate_non_negative_ids(req_ids)
            resolved_ids = await AdvocacyRepository.resolve_aspirations_for_links(
                session,
                aspirasi_ids=req_ids,
                ticket_codes=req_codes,
            )
            await AdvocacyRepository.sync_audience_aspirations(
                session,
                audience_id=int(row.id),
                target_aspiration_ids=resolved_ids,
            )

        await session.commit()
        session.expire_all()
        fresh = await AdvocacyRepository.get_audience_by_id(session, audience_id)
        assert fresh is not None
        logger.info(
            "Audience updated (audience_id=%s, status=%s, linked=%s, actor_id=%s)",
            audience_id,
            fresh.status.value,
            len(fresh.aspirasi_links or []),
            actor_id,
        )
        return AudienceMutationResponse(
            message="Log audiensi kampus berhasil diperbarui.",
            audience=cls._serialize_audience(fresh),
        )

    @classmethod
    async def delete_audience(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        audience_id: int,
    ) -> AudienceMutationResponse:
        actor_id = int(actor_ctx.user.id)
        row = await AdvocacyRepository.get_audience_by_id(session, audience_id)
        if row is None:
            raise NotFoundException(
                message="Log audiensi tidak ditemukan.",
                code="AUDIENCE_NOT_FOUND",
            )
        snapshot = cls._serialize_audience(row)
        AdvocacyRepository.mark_soft_deleted(row, now_utc=datetime.now(timezone.utc))
        await session.commit()
        logger.info("Audience soft-deleted (audience_id=%s, actor_id=%s)", audience_id, actor_id)
        return AudienceMutationResponse(
            message="Log audiensi kampus berhasil diarsipkan.",
            audience=snapshot,
        )

    # -----------------------------------------------------------------------
    # Stage 3: Bank Isu / Rekomendasi Isu & Pemetaan Isu (Bebas PII)
    # -----------------------------------------------------------------------

    @staticmethod
    def _serialize_issue(row: RekomendasiIsu) -> IssueItem:
        author_dto = (
            IssueAuthorSummary(
                id=int(row.dibuat_oleh.id),
                nama=row.dibuat_oleh.nama,
                role=(
                    row.dibuat_oleh.peran.value
                    if hasattr(row.dibuat_oleh.peran, "value")
                    else str(row.dibuat_oleh.peran)
                ),
            )
            if row.dibuat_oleh is not None and row.dibuat_oleh.deleted_at is None
            else None
        )
        cat_dto = IssueCategorySummary(
            id=int(row.kategori.id) if row.kategori is not None else int(row.kategori_id),
            nama=row.kategori.nama if row.kategori is not None else "Kategori Tidak Diketahui",
        )
        return IssueItem(
            id=int(row.id),
            kode=row.kode,
            judul=row.judul,
            kategori=cat_dto,
            cakupan_kampus=row.cakupan_kampus,
            unit_tujuan=row.unit_tujuan,
            urgensi=row.urgensi.value if hasattr(row.urgensi, "value") else str(row.urgensi),
            status=row.status.value if hasattr(row.status, "value") else str(row.status),
            isi_rekomendasi=row.isi_rekomendasi,
            dibuat_oleh=author_dto,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    async def _generate_unique_issue_code(session: AsyncSession) -> str:
        year = datetime.now(timezone.utc).year
        for _ in range(8):
            candidate = f"ISU-{year}-{secrets.token_hex(3).upper()}"
            existing = await AdvocacyRepository.get_issue_by_code_any_state(session, candidate)
            if existing is None:
                return candidate
        raise ConflictException(
            message="Gagal membangkitkan kode rekomendasi unik. Silakan ulangi.",
            code="ISSUE_CODE_GENERATION_FAILED",
        )

    @staticmethod
    async def _resolve_mapping_context_async(
        session: AsyncSession,
        *,
        preset_periode: Optional[str] = None,
        period: Optional[str] = "all",
        date_from: Optional[date] = None,
        date_to: Optional[date] = None,
        kategori_id: Optional[int] = None,
        urgensi: Optional[str] = None,
        unit_tujuan: Optional[str] = None,
        fakultas_id: Optional[int] = None,
        lokasi_id: Optional[int] = None,
        recommendation_status: Optional[str] = None,
    ):
        from app.modules.reports.schemas import ReportPeriodPreset, ReportType
        from app.modules.reports.service import ReportsService

        resolved_preset = ReportPeriodPreset.ALL
        if preset_periode and preset_periode.strip():
            try:
                resolved_preset = ReportPeriodPreset(preset_periode.strip().lower())
            except ValueError as exc:
                raise BadRequestException(
                    message=f"Parameter preset_periode '{preset_periode}' tidak valid.",
                    code="INVALID_PERIOD_PRESET",
                ) from exc

        try:
            return await ReportsService.resolve_context_async(
                session,
                report_type=ReportType.PEMETAAN_ISU,
                preset_periode=resolved_preset,
                period=period or "all",
                date_from=date_from,
                date_to=date_to,
                kategori_id=kategori_id,
                urgensi=urgensi,
                unit_tujuan=unit_tujuan,
                fakultas_id=fakultas_id,
                lokasi_id=lokasi_id,
                recommendation_status=recommendation_status,
            )
        except ValidationException as exc:
            raise BadRequestException(message=exc.message, code="INVALID_TARGET_UNIT") from exc

    @classmethod
    async def get_issue_mapping(
        cls,
        session: AsyncSession,
        *,
        preset_periode: Optional[str] = None,
        period: Optional[str] = "all",
        date_from: Optional[date] = None,
        date_to: Optional[date] = None,
        kategori_id: Optional[int] = None,
        urgensi: Optional[str] = None,
        unit_tujuan: Optional[str] = None,
        fakultas_id: Optional[int] = None,
        lokasi_id: Optional[int] = None,
        recommendation_status: Optional[str] = None,
    ) -> IssueMappingResponse:
        """Aggregate PII-free issue clusters & distributions reusing `ReportsService`/`ReportsRepository`."""
        from app.modules.reports.repository import ReportsRepository

        ctx = await cls._resolve_mapping_context_async(
            session,
            preset_periode=preset_periode,
            period=period,
            date_from=date_from,
            date_to=date_to,
            kategori_id=kategori_id,
            urgensi=urgensi,
            unit_tujuan=unit_tujuan,
            fakultas_id=fakultas_id,
            lokasi_id=lokasi_id,
            recommendation_status=recommendation_status,
        )
        charts = await ReportsRepository.get_pemetaan_isu_charts(session, ctx)
        metrics = await ReportsRepository.get_pemetaan_isu_metrics(
            session,
            ctx,
            start_utc=ctx.period_start_utc,
            end_utc=ctx.period_end_utc,
            precomputed_charts=charts,
        )
        rec_by_status = await AdvocacyRepository.get_recommendation_status_counts(session, ctx)
        raw_clusters = await AdvocacyRepository.get_issue_domain_clusters(session, ctx)

        clusters = [
            IssueClusterItem(
                kategori_id=c["kategori_id"],
                kategori_nama=c["kategori_nama"],
                unit_tujuan=c["unit_tujuan"],
                urgensi=c["urgensi"],
                jumlah_aspirasi=c["jumlah_aspirasi"],
                rekomendasi_terkait=[
                    IssueClusterRecommendationRef(**ref) for ref in c["rekomendasi_terkait"]
                ],
            )
            for c in raw_clusters
        ]

        return IssueMappingResponse(
            generated_at=ctx.generated_at_utc,
            privacy_mode=ctx.effective_privacy_mode.value,
            filters_applied={
                "preset_periode": ctx.preset_periode.value,
                "period": ctx.period,
                "period_label": ctx.period_label,
                "date_from": ctx.date_from.isoformat() if ctx.date_from else None,
                "date_to": ctx.date_to.isoformat() if ctx.date_to else None,
                "kategori_id": ctx.kategori_id,
                "urgensi": ctx.urgensi,
                "unit_tujuan": ctx.unit_tujuan,
                "fakultas_id": ctx.fakultas_id,
                "lokasi_id": ctx.lokasi_id,
                "recommendation_status": ctx.recommendation_status,
            },
            summary=IssueMappingSummary(
                total_isu=int(metrics["total_isu"]),
                tinggi_kritis=int(metrics["tinggi_kritis"]),
                total_rekomendasi=int(metrics["total_rekomendasi"]),
                dominant_category_name=metrics["dominant_category_name"],
                dominant_category_count=int(metrics["dominant_category_count"]),
                dominant_unit_name=metrics["dominant_unit_name"],
                dominant_unit_count=int(metrics["dominant_unit_count"]),
                recommendations_by_status=rec_by_status,
            ),
            distributions=charts,
            clusters=clusters,
        )

    @classmethod
    async def list_issues(
        cls,
        session: AsyncSession,
        *,
        search: Optional[str] = None,
        kategori_id: Optional[int] = None,
        urgensi: Optional[str] = None,
        unit_tujuan: Optional[str] = None,
        cakupan_kampus: Optional[str] = None,
        status: Optional[str] = None,
        include_mapping: bool = True,
        page: int = 1,
        limit: int = 10,
    ) -> IssueListResponse:
        from app.modules.reports.repository import ReportsRepository

        parsed_urgensi = WorkflowService._parse_enum_filter(
            urgensi, UrgensiAspirasi, "INVALID_URGENCY_FILTER", "urgensi"
        )
        parsed_status = WorkflowService._parse_enum_filter(
            status, StatusRekomendasiIsu, "INVALID_ISSUE_STATUS_FILTER", "status"
        )
        parsed_unit = await cls._resolve_filter_unit_spec(session, unit_tujuan)

        rows, total_items = await AdvocacyRepository.list_issues(
            session,
            search=search,
            kategori_id=kategori_id,
            urgensi=parsed_urgensi,
            unit_tujuan=parsed_unit,
            cakupan_kampus=cakupan_kampus,
            status=parsed_status,
            page=page,
            limit=limit,
        )

        mapping_summary: Optional[IssueMappingSummary] = None
        if include_mapping:
            ctx = await cls._resolve_mapping_context_async(
                session,
                kategori_id=kategori_id,
                urgensi=parsed_urgensi.value if parsed_urgensi is not None else None,
                unit_tujuan=parsed_unit.label if parsed_unit is not None else None,
                recommendation_status=parsed_status.value if parsed_status is not None else None,
            )
            metrics = await ReportsRepository.get_pemetaan_isu_metrics(
                session,
                ctx,
                start_utc=ctx.period_start_utc,
                end_utc=ctx.period_end_utc,
            )
            rec_by_status = await AdvocacyRepository.get_recommendation_status_counts(session, ctx)
            mapping_summary = IssueMappingSummary(
                total_isu=int(metrics["total_isu"]),
                tinggi_kritis=int(metrics["tinggi_kritis"]),
                total_rekomendasi=int(metrics["total_rekomendasi"]),
                dominant_category_name=metrics["dominant_category_name"],
                dominant_category_count=int(metrics["dominant_category_count"]),
                dominant_unit_name=metrics["dominant_unit_name"],
                dominant_unit_count=int(metrics["dominant_unit_count"]),
                recommendations_by_status=rec_by_status,
            )

        return IssueListResponse(
            data=[cls._serialize_issue(r) for r in rows],
            meta=build_pagination_meta(page, limit, total_items),
            mapping_summary=mapping_summary,
        )

    @classmethod
    async def get_issue_detail(
        cls,
        session: AsyncSession,
        *,
        issue_id: int,
    ) -> IssueItem:
        row = await AdvocacyRepository.get_issue_by_id(session, issue_id)
        if row is None:
            raise NotFoundException(
                message="Rekomendasi isu tidak ditemukan.",
                code="ISSUE_NOT_FOUND",
            )
        return cls._serialize_issue(row)

    @classmethod
    async def create_issue(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        payload: IssueCreateRequest,
    ) -> IssueMutationResponse:
        actor_id = int(actor_ctx.user.id)

        judul = payload.judul.strip()
        if len(judul) < 3:
            raise BadRequestException(
                message="Judul rekomendasi isu minimal 3 karakter.",
                code="INVALID_ISSUE_TITLE",
            )
        cakupan = payload.cakupan_kampus.strip()
        if len(cakupan) < 2:
            raise BadRequestException(
                message="Cakupan kampus minimal 2 karakter.",
                code="INVALID_ISSUE_SCOPE",
            )
        isi = payload.isi_rekomendasi.strip()
        if len(isi) < 10:
            raise BadRequestException(
                message="Isi rekomendasi kebijakan minimal 10 karakter.",
                code="INVALID_ISSUE_CONTENT",
            )

        category = await AdvocacyRepository.get_active_category_by_id(session, payload.kategori_id)
        if category is None:
            raise NotFoundException(
                message="Kategori aspirasi tidak ditemukan atau berstatus nonaktif.",
                code="CATEGORY_NOT_FOUND",
            )

        unit_id, canonical_unit = await cls._resolve_active_unit_for_write(
            session,
            payload.unit_tujuan,
        )

        if payload.kode is not None:
            resolved_kode = payload.kode.strip()
            if len(resolved_kode) < 3:
                raise BadRequestException(
                    message="Kode rekomendasi isu minimal 3 karakter.",
                    code="INVALID_ISSUE_CODE",
                )
            existing = await AdvocacyRepository.get_issue_by_code_any_state(session, resolved_kode)
            if existing is not None:
                raise ConflictException(
                    message=f"Kode rekomendasi isu '{resolved_kode}' sudah digunakan.",
                    code="DUPLICATE_ISSUE_CODE",
                )
        else:
            resolved_kode = await cls._generate_unique_issue_code(session)

        issue = AdvocacyRepository.create_issue(
            session,
            kode=resolved_kode,
            judul=judul,
            kategori_id=int(category.id),
            cakupan_kampus=cakupan,
            unit_tujuan_id=unit_id,
            unit_tujuan=canonical_unit,
            urgensi=payload.urgensi,
            status=payload.status,
            isi_rekomendasi=isi,
            dibuat_oleh_id=actor_id,
        )
        try:
            await session.flush()
            issue_id = int(issue.id)
            await session.commit()
        except IntegrityError as exc:
            await session.rollback()
            raise ConflictException(
                message=f"Kode rekomendasi isu '{resolved_kode}' sudah terdaftar.",
                code="DUPLICATE_ISSUE_CODE",
            ) from exc

        fresh = await AdvocacyRepository.get_issue_by_id(session, issue_id)
        assert fresh is not None
        logger.info(
            "Issue recommendation created (issue_id=%s, kode=%s, kategori_id=%s, unit=%s, status=%s, actor_id=%s)",
            issue_id,
            fresh.kode,
            fresh.kategori_id,
            fresh.unit_tujuan,
            fresh.status.value,
            actor_id,
        )
        return IssueMutationResponse(
            message="Rekomendasi isu strategis berhasil ditambahkan ke Bank Isu.",
            issue=cls._serialize_issue(fresh),
        )

    @classmethod
    async def update_issue(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        issue_id: int,
        payload: IssueUpdateRequest,
    ) -> IssueMutationResponse:
        actor_id = int(actor_ctx.user.id)
        fields = payload.model_fields_set

        row = await AdvocacyRepository.get_issue_by_id(session, issue_id)
        if row is None:
            raise NotFoundException(
                message="Rekomendasi isu tidak ditemukan.",
                code="ISSUE_NOT_FOUND",
            )

        if "kode" in fields:
            if payload.kode is None or len(payload.kode.strip()) < 3:
                raise BadRequestException(
                    message="Kode rekomendasi isu tidak boleh kosong (minimal 3 karakter).",
                    code="INVALID_ISSUE_CODE",
                )
            new_kode = payload.kode.strip()
            existing = await AdvocacyRepository.get_issue_by_code_any_state(session, new_kode)
            if existing is not None and int(existing.id) != int(row.id):
                raise ConflictException(
                    message=f"Kode rekomendasi isu '{new_kode}' sudah digunakan.",
                    code="DUPLICATE_ISSUE_CODE",
                )
            row.kode = new_kode

        if "judul" in fields:
            if payload.judul is None or len(payload.judul.strip()) < 3:
                raise BadRequestException(
                    message="Judul rekomendasi isu minimal 3 karakter.",
                    code="INVALID_ISSUE_TITLE",
                )
            row.judul = payload.judul.strip()

        if "kategori_id" in fields:
            if payload.kategori_id is None:
                raise BadRequestException(
                    message="Kategori isu tidak boleh dikosongkan.",
                    code="INVALID_CATEGORY",
                )
            category = await AdvocacyRepository.get_active_category_by_id(session, payload.kategori_id)
            if category is None:
                raise NotFoundException(
                    message="Kategori aspirasi tidak ditemukan atau berstatus nonaktif.",
                    code="CATEGORY_NOT_FOUND",
                )
            row.kategori_id = int(category.id)

        if "cakupan_kampus" in fields:
            if payload.cakupan_kampus is None or len(payload.cakupan_kampus.strip()) < 2:
                raise BadRequestException(
                    message="Cakupan kampus minimal 2 karakter.",
                    code="INVALID_ISSUE_SCOPE",
                )
            row.cakupan_kampus = payload.cakupan_kampus.strip()

        if "unit_tujuan" in fields:
            if payload.unit_tujuan is None:
                raise BadRequestException(
                    message="Unit tujuan tidak boleh dikosongkan.",
                    code="INVALID_TARGET_UNIT",
                )
            unit_id, canonical_unit = await cls._resolve_active_unit_for_write(
                session,
                payload.unit_tujuan,
            )
            row.unit_tujuan_id = unit_id
            row.unit_tujuan = canonical_unit

        if "urgensi" in fields and payload.urgensi is not None:
            row.urgensi = payload.urgensi

        if "status" in fields and payload.status is not None:
            row.status = payload.status

        if "isi_rekomendasi" in fields:
            if payload.isi_rekomendasi is None or len(payload.isi_rekomendasi.strip()) < 10:
                raise BadRequestException(
                    message="Isi rekomendasi kebijakan minimal 10 karakter.",
                    code="INVALID_ISSUE_CONTENT",
                )
            row.isi_rekomendasi = payload.isi_rekomendasi.strip()

        try:
            await session.commit()
        except IntegrityError as exc:
            await session.rollback()
            raise ConflictException(
                message="Kode rekomendasi isu bertentangan dengan data yang sudah ada.",
                code="DUPLICATE_ISSUE_CODE",
            ) from exc

        fresh = await AdvocacyRepository.get_issue_by_id(session, issue_id)
        assert fresh is not None
        logger.info(
            "Issue recommendation updated (issue_id=%s, status=%s, urgensi=%s, actor_id=%s)",
            issue_id,
            fresh.status.value,
            fresh.urgensi.value,
            actor_id,
        )
        return IssueMutationResponse(
            message="Rekomendasi isu strategis berhasil diperbarui.",
            issue=cls._serialize_issue(fresh),
        )

    @classmethod
    async def delete_issue(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        issue_id: int,
    ) -> IssueMutationResponse:
        actor_id = int(actor_ctx.user.id)
        row = await AdvocacyRepository.get_issue_by_id(session, issue_id)
        if row is None:
            raise NotFoundException(
                message="Rekomendasi isu tidak ditemukan.",
                code="ISSUE_NOT_FOUND",
            )
        snapshot = cls._serialize_issue(row)
        AdvocacyRepository.mark_soft_deleted(row, now_utc=datetime.now(timezone.utc))
        await session.commit()
        logger.info("Issue recommendation soft-deleted (issue_id=%s, actor_id=%s)", issue_id, actor_id)
        return IssueMutationResponse(
            message="Rekomendasi isu strategis berhasil diarsipkan.",
            issue=snapshot,
        )

    # -----------------------------------------------------------------------
    # Stage 4: Agenda Parlemen (`agenda_parlemen`)
    # -----------------------------------------------------------------------

    @staticmethod
    def _serialize_agenda(row: AgendaParlemen) -> AgendaItem:
        return AgendaItem(
            id=int(row.id),
            judul=row.judul,
            jenis=row.jenis,
            tanggal=row.tanggal,
            waktu_label=row.waktu_label,
            lokasi=row.lokasi,
            penyelenggara=row.penyelenggara,
            status=row.status.value if hasattr(row.status, "value") else str(row.status),
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @classmethod
    async def list_agendas(
        cls,
        session: AsyncSession,
        *,
        search: Optional[str] = None,
        jenis: Optional[str] = None,
        status: Optional[str] = None,
        period: Optional[str] = "all",
        date_from: Optional[date] = None,
        date_to: Optional[date] = None,
        page: int = 1,
        limit: int = 10,
    ) -> AgendaListResponse:
        parsed_status = WorkflowService._parse_enum_filter(
            status, StatusAgendaParlemen, "INVALID_AGENDA_STATUS_FILTER", "status"
        )
        period_key, p_start, p_end = DashboardService._parse_period(period)
        if period_key != "all" and (date_from is not None or date_to is not None):
            raise BadRequestException(
                message="Parameter period selain 'all' tidak boleh digabungkan dengan date_from/date_to.",
                code="INVALID_FILTER_COMBINATION",
            )
        WorkflowService._parse_date_range(date_from, date_to, label="tanggal agenda")

        eff_from = p_start.date() if p_start is not None else date_from
        eff_to = p_end.date() if p_end is not None else date_to

        rows, total_items = await AdvocacyRepository.list_agendas(
            session,
            search=search,
            jenis=jenis,
            status=parsed_status,
            date_from=eff_from,
            date_to=eff_to,
            page=page,
            limit=limit,
        )
        return AgendaListResponse(
            data=[cls._serialize_agenda(r) for r in rows],
            meta=build_pagination_meta(page, limit, total_items),
        )

    @classmethod
    async def get_agenda_detail(
        cls,
        session: AsyncSession,
        *,
        agenda_id: int,
    ) -> AgendaItem:
        row = await AdvocacyRepository.get_agenda_by_id(session, agenda_id)
        if row is None:
            raise NotFoundException(
                message="Agenda parlemen tidak ditemukan.",
                code="AGENDA_NOT_FOUND",
            )
        return cls._serialize_agenda(row)

    @classmethod
    async def create_agenda(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        payload: AgendaCreateRequest,
    ) -> AgendaMutationResponse:
        actor_id = int(actor_ctx.user.id)
        judul = payload.judul.strip()
        if len(judul) < 3:
            raise BadRequestException(
                message="Judul agenda parlemen minimal 3 karakter.",
                code="INVALID_AGENDA_TITLE",
            )
        jenis = payload.jenis.strip()
        if len(jenis) < 2:
            raise BadRequestException(
                message="Jenis agenda parlemen minimal 2 karakter.",
                code="INVALID_AGENDA_TYPE",
            )
        resolved_waktu = cls.resolve_waktu_label(
            waktu_label=payload.waktu_label,
            waktu_mulai=payload.waktu_mulai,
            waktu_selesai=payload.waktu_selesai,
        )

        agenda = AdvocacyRepository.create_agenda(
            session,
            judul=judul,
            jenis=jenis,
            tanggal=payload.tanggal,
            waktu_label=resolved_waktu,
            lokasi=payload.lokasi.strip() if (payload.lokasi and payload.lokasi.strip()) else None,
            penyelenggara=(
                payload.penyelenggara.strip()
                if (payload.penyelenggara and payload.penyelenggara.strip())
                else None
            ),
            status=payload.status,
        )
        await session.flush()
        agenda_id = int(agenda.id)
        await session.commit()

        fresh = await AdvocacyRepository.get_agenda_by_id(session, agenda_id)
        assert fresh is not None
        logger.info(
            "Parliament agenda created (agenda_id=%s, jenis=%s, tanggal=%s, status=%s, actor_id=%s)",
            agenda_id,
            fresh.jenis,
            fresh.tanggal.isoformat(),
            fresh.status.value,
            actor_id,
        )
        return AgendaMutationResponse(
            message="Agenda parlemen berhasil dijadwalkan.",
            agenda=cls._serialize_agenda(fresh),
        )

    @classmethod
    async def update_agenda(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        agenda_id: int,
        payload: AgendaUpdateRequest,
    ) -> AgendaMutationResponse:
        actor_id = int(actor_ctx.user.id)
        fields = payload.model_fields_set

        row = await AdvocacyRepository.get_agenda_by_id(session, agenda_id)
        if row is None:
            raise NotFoundException(
                message="Agenda parlemen tidak ditemukan.",
                code="AGENDA_NOT_FOUND",
            )

        if "judul" in fields:
            if payload.judul is None or len(payload.judul.strip()) < 3:
                raise BadRequestException(
                    message="Judul agenda parlemen minimal 3 karakter.",
                    code="INVALID_AGENDA_TITLE",
                )
            row.judul = payload.judul.strip()

        if "jenis" in fields:
            if payload.jenis is None or len(payload.jenis.strip()) < 2:
                raise BadRequestException(
                    message="Jenis agenda parlemen minimal 2 karakter.",
                    code="INVALID_AGENDA_TYPE",
                )
            row.jenis = payload.jenis.strip()

        if "tanggal" in fields:
            if payload.tanggal is None:
                raise BadRequestException(
                    message="Tanggal agenda tidak boleh dikosongkan.",
                    code="INVALID_AGENDA_DATE",
                )
            row.tanggal = payload.tanggal

        if any(k in fields for k in ("waktu_label", "waktu_mulai", "waktu_selesai")):
            row.waktu_label = cls.resolve_waktu_label(
                waktu_label=payload.waktu_label,
                waktu_mulai=payload.waktu_mulai,
                waktu_selesai=payload.waktu_selesai,
            )

        if "lokasi" in fields:
            row.lokasi = (
                payload.lokasi.strip() if (payload.lokasi and payload.lokasi.strip()) else None
            )

        if "penyelenggara" in fields:
            row.penyelenggara = (
                payload.penyelenggara.strip()
                if (payload.penyelenggara and payload.penyelenggara.strip())
                else None
            )

        if "status" in fields and payload.status is not None:
            row.status = payload.status

        await session.commit()
        fresh = await AdvocacyRepository.get_agenda_by_id(session, agenda_id)
        assert fresh is not None
        logger.info(
            "Parliament agenda updated (agenda_id=%s, status=%s, actor_id=%s)",
            agenda_id,
            fresh.status.value,
            actor_id,
        )
        return AgendaMutationResponse(
            message="Agenda parlemen berhasil diperbarui.",
            agenda=cls._serialize_agenda(fresh),
        )

    @classmethod
    async def delete_agenda(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        agenda_id: int,
    ) -> AgendaMutationResponse:
        actor_id = int(actor_ctx.user.id)
        row = await AdvocacyRepository.get_agenda_by_id(session, agenda_id)
        if row is None:
            raise NotFoundException(
                message="Agenda parlemen tidak ditemukan.",
                code="AGENDA_NOT_FOUND",
            )
        snapshot = cls._serialize_agenda(row)
        AdvocacyRepository.mark_soft_deleted(row, now_utc=datetime.now(timezone.utc))
        await session.commit()
        logger.info("Parliament agenda soft-deleted (agenda_id=%s, actor_id=%s)", agenda_id, actor_id)
        return AgendaMutationResponse(
            message="Agenda parlemen berhasil diarsipkan.",
            agenda=snapshot,
        )
