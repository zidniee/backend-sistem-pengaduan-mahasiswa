"""Deterministic workflow state machine, transition validation, and SLA helpers.

Strictly implements the documented 2-enum Commission I workflow matrix from
`docs/business-rules.md` §8.1–§8.2 without inventing undocumented transitions.
"""

from datetime import datetime, timedelta, timezone
import enum
from typing import Dict, FrozenSet, Optional

from app.core.exceptions import ConflictException
from app.modules.aspirations.models import StatusAspirasi, StatusVerifikasi

DEFAULT_CASE_SLA_DAYS: int = 7


class VerificationAction(str, enum.Enum):
    """Supported Commission I intake verification actions (business-rules.md §8.2)."""

    ACCEPT = "accept"
    REQUEST_INFO = "request_info"
    REOPEN_VERIFICATION = "reopen_verification"
    REJECT = "reject"


# Legal intake verification transitions: action -> allowed source StatusVerifikasi values
ALLOWED_VERIFICATION_SOURCES: Dict[VerificationAction, FrozenSet[StatusVerifikasi]] = {
    VerificationAction.REQUEST_INFO: frozenset({StatusVerifikasi.MENUNGGU_VERIFIKASI}),
    VerificationAction.REOPEN_VERIFICATION: frozenset({StatusVerifikasi.BUTUH_INFO}),
    VerificationAction.ACCEPT: frozenset(
        {StatusVerifikasi.MENUNGGU_VERIFIKASI, StatusVerifikasi.BUTUH_INFO}
    ),
    VerificationAction.REJECT: frozenset(
        {StatusVerifikasi.MENUNGGU_VERIFIKASI, StatusVerifikasi.BUTUH_INFO}
    ),
}

# Legal sources for promotion to operational case (business-rules.md §8.2)
ALLOWED_PROMOTION_SOURCES: FrozenSet[StatusVerifikasi] = frozenset(
    {
        StatusVerifikasi.MENUNGGU_VERIFIKASI,
        StatusVerifikasi.BUTUH_INFO,
        StatusVerifikasi.DITERIMA,
    }
)

# Legal operational case status transitions (business-rules.md §8.2)
ALLOWED_CASE_STATUS_TRANSITIONS: Dict[StatusAspirasi, FrozenSet[StatusAspirasi]] = {
    StatusAspirasi.DITINJAU: frozenset(
        {
            StatusAspirasi.DITINDAKLANJUTI,
            StatusAspirasi.MENUNGGU_TANGGAPAN,
            StatusAspirasi.SELESAI,
        }
    ),
    StatusAspirasi.DITINDAKLANJUTI: frozenset(
        {
            StatusAspirasi.MENUNGGU_TANGGAPAN,
            StatusAspirasi.SELESAI,
        }
    ),
    StatusAspirasi.MENUNGGU_TANGGAPAN: frozenset(
        {
            StatusAspirasi.DITINDAKLANJUTI,
            StatusAspirasi.SELESAI,
        }
    ),
    StatusAspirasi.SELESAI: frozenset(
        {
            StatusAspirasi.DITINDAKLANJUTI,
        }
    ),
}

ACTIVE_CASE_STATUSES: FrozenSet[StatusAspirasi] = frozenset(
    {
        StatusAspirasi.DITINJAU,
        StatusAspirasi.DITINDAKLANJUTI,
        StatusAspirasi.MENUNGGU_TANGGAPAN,
    }
)


def validate_verification_transition(
    *,
    current_verifikasi: StatusVerifikasi,
    current_status: StatusAspirasi,
    action: VerificationAction,
) -> tuple[StatusVerifikasi, StatusAspirasi]:
    """Validate and resolve target 2-enum state for an intake verification action."""
    if current_verifikasi == StatusVerifikasi.DITERUSKAN_KASUS:
        raise ConflictException(
            message="Aspirasi sudah dipromosikan menjadi kasus operasional dan tidak dapat diverifikasi ulang.",
            code="INVALID_WORKFLOW_TRANSITION",
        )
    if current_status == StatusAspirasi.DITOLAK or current_verifikasi == StatusVerifikasi.DITOLAK:
        raise ConflictException(
            message="Aspirasi yang sudah ditolak tidak dapat diubah status verifikasinya.",
            code="INVALID_WORKFLOW_TRANSITION",
        )

    allowed_sources = ALLOWED_VERIFICATION_SOURCES[action]
    if current_verifikasi not in allowed_sources:
        raise ConflictException(
            message=(
                f"Aksi verifikasi '{action.value}' tidak diizinkan dari status verifikasi "
                f"'{current_verifikasi.value}'."
            ),
            code="INVALID_WORKFLOW_TRANSITION",
        )

    if action == VerificationAction.REQUEST_INFO:
        return StatusVerifikasi.BUTUH_INFO, StatusAspirasi.DITERIMA
    if action == VerificationAction.REOPEN_VERIFICATION:
        return StatusVerifikasi.MENUNGGU_VERIFIKASI, StatusAspirasi.DITERIMA
    if action == VerificationAction.ACCEPT:
        return StatusVerifikasi.DITERIMA, StatusAspirasi.DITERIMA
    return StatusVerifikasi.DITOLAK, StatusAspirasi.DITOLAK


def validate_promotion_eligibility(
    *,
    current_verifikasi: StatusVerifikasi,
    current_status: StatusAspirasi,
    nomor_kasus: Optional[str],
) -> None:
    """Ensure aspiration is eligible to be promoted to an operational case."""
    if current_verifikasi == StatusVerifikasi.DITERUSKAN_KASUS or nomor_kasus is not None:
        raise ConflictException(
            message="Aspirasi ini sudah dipromosikan menjadi kasus operasional.",
            code="CASE_ALREADY_PROMOTED",
        )
    if (
        current_verifikasi not in ALLOWED_PROMOTION_SOURCES
        or current_status in {StatusAspirasi.DITOLAK, StatusAspirasi.SELESAI}
    ):
        raise ConflictException(
            message=(
                f"Aspirasi dengan status '{current_status.value}' / '{current_verifikasi.value}' "
                "tidak dapat dipromosikan menjadi kasus operasional."
            ),
            code="INVALID_WORKFLOW_TRANSITION",
        )


def validate_case_status_transition(
    *,
    current_status: StatusAspirasi,
    target_status: StatusAspirasi,
) -> bool:
    """Validate operational case status transition; return True iff transition is a re-open."""
    if current_status == target_status:
        raise ConflictException(
            message=f"Kasus sudah berada pada status '{current_status.value}'.",
            code="INVALID_WORKFLOW_TRANSITION",
        )
    allowed_targets = ALLOWED_CASE_STATUS_TRANSITIONS.get(current_status, frozenset())
    if target_status not in allowed_targets:
        raise ConflictException(
            message=(
                f"Transisi status kasus dari '{current_status.value}' ke '{target_status.value}' "
                "tidak diizinkan oleh aturan workflow."
            ),
            code="INVALID_WORKFLOW_TRANSITION",
        )
    return (
        current_status == StatusAspirasi.SELESAI
        and target_status == StatusAspirasi.DITINDAKLANJUTI
    )


def compute_sla_deadline(
    *,
    started_at_utc: datetime,
    explicit_sla_days: Optional[int] = None,
    category_sla_days: Optional[int] = None,
) -> datetime:
    """Compute UTC SLA deadline from explicit override, category default, or 7-day fallback."""
    base_utc = (
        started_at_utc.replace(tzinfo=timezone.utc)
        if started_at_utc.tzinfo is None
        else started_at_utc.astimezone(timezone.utc)
    )
    days = (
        explicit_sla_days
        if explicit_sla_days is not None
        else (category_sla_days if category_sla_days is not None else DEFAULT_CASE_SLA_DAYS)
    )
    return base_utc + timedelta(days=days)
