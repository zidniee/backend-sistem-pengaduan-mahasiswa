"""HTTP endpoints for Commission I Dashboard Summary & Team analytics."""

from datetime import date
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, Query, status

from app.core.response import ApiErrorResponse
from app.models.dependencies import DatabaseSession
from app.modules.dashboard.schemas import DashboardSummaryResponse, DashboardTeamResponse
from app.modules.dashboard.service import DashboardService
from app.modules.rbac import AuthorizationContext, PermissionCode, require_permissions

router = APIRouter(prefix="/dashboard", tags=["Dashboard — Summary & Tim"])

DashboardViewAuth = Annotated[
    AuthorizationContext,
    Depends(require_permissions(PermissionCode.DASHBOARD_VIEW)),
]

_DASHBOARD_ERROR_RESPONSES = {
    status.HTTP_400_BAD_REQUEST: {"model": ApiErrorResponse},
    status.HTTP_401_UNAUTHORIZED: {"model": ApiErrorResponse},
    status.HTTP_403_FORBIDDEN: {"model": ApiErrorResponse},
    status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ApiErrorResponse},
    status.HTTP_429_TOO_MANY_REQUESTS: {"model": ApiErrorResponse},
    status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ApiErrorResponse},
    status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ApiErrorResponse},
}


@router.get(
    "/summary",
    response_model=DashboardSummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Ringkasan KPI, distribusi isu, tren bulanan, ML & aktivitas dashboard (dashboard.view)",
    responses=_DASHBOARD_ERROR_RESPONSES,
)
async def get_dashboard_summary(
    _actor_ctx: DashboardViewAuth,
    db: DatabaseSession,
    period: str = Query("all", max_length=16, description="Periode: 'all', 'YYYY', atau 'YYYY-MM' (UTC)"),
    range_months: int = Query(6, alias="range", ge=3, le=24, description="Rentang tren bulanan (3..24)"),
    date_from: Optional[date] = Query(None, description="Tanggal mulai UTC inklusif (khusus period='all')"),
    date_to: Optional[date] = Query(None, description="Tanggal akhir UTC inklusif (khusus period='all')"),
    kategori_id: Optional[int] = Query(None, ge=1),
    urgensi: Optional[str] = Query(None, max_length=30),
    unit_tujuan: Optional[str] = Query(None, max_length=150),
    status_filter: Optional[str] = Query(None, alias="status", max_length=40),
    view: Literal["full", "counts"] = Query("full"),
) -> DashboardSummaryResponse:
    """Return SQL-aggregated Commission I KPI summary, distributions, trends, and alerts."""
    return await DashboardService.get_summary(
        db,
        period=period,
        range_months=range_months,
        date_from=date_from,
        date_to=date_to,
        kategori_id=kategori_id,
        urgensi=urgensi,
        unit_tujuan=unit_tujuan,
        status=status_filter,
        view=view,
    )


@router.get(
    "/team",
    response_model=DashboardTeamResponse,
    status_code=status.HTTP_200_OK,
    summary="Direktori tim, beban kasus aktif PIC, & perkembangan penanganan (dashboard.view)",
    responses=_DASHBOARD_ERROR_RESPONSES,
)
async def get_dashboard_team(
    _actor_ctx: DashboardViewAuth,
    db: DatabaseSession,
    period: str = Query("all", max_length=16, description="Periode statistik selesai/SLA: 'all', 'YYYY', atau 'YYYY-MM' (UTC)"),
    date_from: Optional[date] = Query(None, description="Tanggal mulai UTC inklusif (khusus period='all')"),
    date_to: Optional[date] = Query(None, description="Tanggal akhir UTC inklusif (khusus period='all')"),
    kategori_id: Optional[int] = Query(None, ge=1),
    urgensi: Optional[str] = Query(None, max_length=30),
    unit_tujuan: Optional[str] = Query(None, max_length=150),
    view: Literal["full", "directory"] = Query("full"),
) -> DashboardTeamResponse:
    """Return Commission I active team workload, capacity utilization, and case progression."""
    return await DashboardService.get_team_overview(
        db,
        period=period,
        date_from=date_from,
        date_to=date_to,
        kategori_id=kategori_id,
        urgensi=urgensi,
        unit_tujuan=unit_tujuan,
        view=view,
    )
