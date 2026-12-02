"""Server-side privacy, status mapping, expiry, and restricted contact access policies."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

from app.core.config import settings
from app.modules.aspirations.models import Aspirasi, ModeIdentitas, StatusAspirasi, StatusVerifikasi
from app.modules.rbac.constants import PermissionCode
from app.modules.rbac.service import AuthorizationContext, RbacService


def ensure_utc(dt: datetime) -> datetime:
    """Ensure a datetime retrieved from MySQL is timezone-aware UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def map_public_status_and_progress(
    status_verifikasi: StatusVerifikasi,
    status_aspirasi: StatusAspirasi,
) -> tuple[str, int]:
    """Deterministically map 2-enum DB state to public label and progress % (business-rules.md §8.1)."""
    if status_aspirasi == StatusAspirasi.DITOLAK or status_verifikasi == StatusVerifikasi.DITOLAK:
        return "Ditolak", 15
    if status_aspirasi == StatusAspirasi.SELESAI:
        return "Selesai", 100
    if status_aspirasi == StatusAspirasi.MENUNGGU_TANGGAPAN:
        return "Menunggu Tindak Lanjut", 85
    if status_aspirasi == StatusAspirasi.DITINDAKLANJUTI:
        return "Dalam Penanganan", 75
    if status_aspirasi == StatusAspirasi.DITINJAU:
        return "Dalam Penanganan", 50
    if status_verifikasi == StatusVerifikasi.DITERIMA:
        return "Diverifikasi", 45
    if status_verifikasi == StatusVerifikasi.BUTUH_INFO:
        return "Menunggu Verifikasi", 30
    return "Menunggu Verifikasi", 25


def resolve_effective_access_code_expiry(aspiration: Aspirasi) -> Optional[datetime]:
    """Compute effective access-code expiry timestamp (`selesai_pada + 30 days` per D-05)."""
    if aspiration.kode_akses_expires_at is not None:
        return ensure_utc(aspiration.kode_akses_expires_at)
    if aspiration.selesai_pada is not None:
        return ensure_utc(aspiration.selesai_pada) + timedelta(days=settings.ACCESS_CODE_GRACE_DAYS)
    return None


def is_access_code_expired(
    aspiration: Aspirasi,
    *,
    now_utc: Optional[datetime] = None,
) -> bool:
    """Return True iff the non-login tracking access code has passed its expiration window."""
    effective_expiry = resolve_effective_access_code_expiry(aspiration)
    if effective_expiry is None:
        return False
    current = ensure_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
    return current > effective_expiry


def can_submit_survey(
    aspiration: Aspirasi,
    *,
    survey_submitted: bool,
    is_owner_session: bool,
    now_utc: Optional[datetime] = None,
) -> bool:
    """Determine whether the verified reporter may currently submit a post-Selesai survey."""
    if survey_submitted or aspiration.status != StatusAspirasi.SELESAI:
        return False
    if is_owner_session:
        return True
    return not is_access_code_expired(aspiration, now_utc=now_utc)


@dataclass(frozen=True)
class RestrictedFollowUpContact:
    """Restricted follow-up contact view strictly separating contact from anonymous identity."""

    is_anonymous: bool
    email_pelapor: Optional[str]
    whatsapp_pelapor: Optional[str]
    nama_pelapor: Optional[str] = None
    nim_pelapor: Optional[str] = None


@dataclass(frozen=True)
class InternalListReporterProjection:
    """Safe reporter summary for internal list/search responses (zero leakage for anonymous rows)."""

    is_anonymous: bool
    label_pelapor: str
    nama_pelapor: Optional[str] = None
    nim_pelapor: Optional[str] = None


class AspirationPrivacyPolicy:
    """Centralized server-side enforcement of reporter anonymity and contact access rules."""

    @staticmethod
    def resolve_reporter_contact_for_actor(
        aspiration: Aspirasi,
        actor_ctx: AuthorizationContext,
    ) -> RestrictedFollowUpContact:
        """Enforce D-03 & D-04: only koordinator or assigned PIC anggota may view follow-up contact.

        On anonymous aspirations (`mode_identitas == 'anonim'`), personal identity (`nama_pelapor`,
        `nim_pelapor`, `pelapor_id`, `fakultas`, `prodi`) is ALWAYS stripped even for authorized staff;
        only voluntary follow-up contact (`email_pelapor`, `whatsapp_pelapor`) is returned.
        Non-PIC anggota, mahasiswa, and super_admin are denied server-side with 403.
        """
        # Enforce live DB RBAC + object-level PIC ownership via centralized RbacService
        RbacService.ensure_case_access(
            actor_ctx,
            assignee_id=aspiration.penanggung_jawab_id,
            require_update=False,
        )

        if aspiration.mode_identitas == ModeIdentitas.ANONIM:
            return RestrictedFollowUpContact(
                is_anonymous=True,
                email_pelapor=aspiration.email_pelapor,
                whatsapp_pelapor=aspiration.whatsapp_pelapor,
                nama_pelapor=None,
                nim_pelapor=None,
            )

        return RestrictedFollowUpContact(
            is_anonymous=False,
            email_pelapor=aspiration.email_pelapor,
            whatsapp_pelapor=aspiration.whatsapp_pelapor,
            nama_pelapor=aspiration.nama_pelapor,
            nim_pelapor=aspiration.nim_pelapor,
        )

    @staticmethod
    def project_internal_list_reporter(aspiration: Aspirasi) -> InternalListReporterProjection:
        """Strip all identity and voluntary contact from list/search views on anonymous rows."""
        if aspiration.mode_identitas == ModeIdentitas.ANONIM:
            return InternalListReporterProjection(
                is_anonymous=True,
                label_pelapor="Anonim",
                nama_pelapor=None,
                nim_pelapor=None,
            )
        return InternalListReporterProjection(
            is_anonymous=False,
            label_pelapor=aspiration.nama_pelapor or "Mahasiswa UMS",
            nama_pelapor=aspiration.nama_pelapor,
            nim_pelapor=aspiration.nim_pelapor,
        )

    @staticmethod
    def can_view_voluntary_anonymous_contact(
        aspiration: Aspirasi,
        actor_ctx: AuthorizationContext,
    ) -> bool:
        """Boolean helper reflecting whether `actor_ctx` is koordinator or assigned PIC anggota."""
        if not actor_ctx.role_known:
            return False
        if actor_ctx.has_permission(PermissionCode.ASPIRATION_VIEW):
            return True
        if (
            actor_ctx.has_permission(PermissionCode.CASE_VIEW_OWN)
            and aspiration.penanggung_jawab_id is not None
            and aspiration.penanggung_jawab_id == actor_ctx.user.id
        ):
            return True
        return False
