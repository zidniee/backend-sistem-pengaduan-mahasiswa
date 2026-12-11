import calendar
import re
from datetime import datetime, timezone
from typing import List, Optional, Tuple

from app.core.exceptions import BadRequestException

_YEAR_PATTERN = re.compile(r"^(\d{4})$")
_YEAR_MONTH_PATTERN = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")

_MONTH_LABELS_ID = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "Mei",
    "Jun",
    "Jul",
    "Agu",
    "Sep",
    "Okt",
    "Nov",
    "Des",
)


def parse_utc_period(
    raw_period: Optional[str],
    *,
    allow_empty_as_all: bool = True,
) -> Tuple[str, Optional[datetime], Optional[datetime]]:
    """Parse and strictly validate a UTC period filter ('all', 'YYYY', or 'YYYY-MM')."""
    if raw_period is None:
        return "all", None, None

    cleaned = raw_period.strip()
    if not cleaned:
        if allow_empty_as_all:
            return "all", None, None
        raise BadRequestException(
            message="Parameter period tidak boleh kosong. Gunakan 'all', 'YYYY', atau 'YYYY-MM'.",
            code="INVALID_PERIOD",
        )

    if cleaned.lower() == "all":
        return "all", None, None

    m_year = _YEAR_PATTERN.match(cleaned)
    if m_year:
        year = int(m_year.group(1))
        if not (2000 <= year <= 2100):
            raise BadRequestException(
                message=f"Tahun pada parameter period '{cleaned}' di luar rentang valid (2000-2100).",
                code="INVALID_PERIOD",
            )
        start = datetime(year, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
        end = datetime(year, 12, 31, 23, 59, 59, 999999, tzinfo=timezone.utc)
        return f"{year:04d}", start, end

    m_ym = _YEAR_MONTH_PATTERN.match(cleaned)
    if m_ym:
        year = int(m_ym.group(1))
        month = int(m_ym.group(2))
        if not (2000 <= year <= 2100) or not (1 <= month <= 12):
            raise BadRequestException(
                message=f"Format period '{cleaned}' tidak valid. Gunakan 'all', 'YYYY', atau 'YYYY-MM'.",
                code="INVALID_PERIOD",
            )
        last_day = calendar.monthrange(year, month)[1]
        start = datetime(year, month, 1, 0, 0, 0, tzinfo=timezone.utc)
        end = datetime(year, month, last_day, 23, 59, 59, 999999, tzinfo=timezone.utc)
        return f"{year:04d}-{month:02d}", start, end

    raise BadRequestException(
        message=f"Format period '{cleaned}' tidak valid. Gunakan 'all', 'YYYY', atau 'YYYY-MM'.",
        code="INVALID_PERIOD",
    )


def format_month_label_id(ym: str) -> str:
    """Format 'YYYY-MM' into a concise Indonesian label like 'Des 2026'."""
    year_str, month_str = ym.split("-", 1)
    month_idx = int(month_str) - 1
    return f"{_MONTH_LABELS_ID[month_idx]} {year_str}"


def build_utc_month_window(
    period_key: str,
    period_start: Optional[datetime],
    period_end: Optional[datetime],
    now_utc: datetime,
    *,
    default_months: int = 6,
) -> Tuple[List[str], datetime, datetime]:
    """Return ordered 'YYYY-MM' keys and UTC window bounds for trend queries."""
    if period_key != "all" and period_start is not None and period_end is not None:
        if len(period_key) == 4:
            year = int(period_key)
            return [f"{year:04d}-{m:02d}" for m in range(1, 13)], period_start, period_end
        return [period_key], period_start, period_end

    ref_year = now_utc.year
    ref_month = now_utc.month
    total_index = ref_year * 12 + (ref_month - 1)
    month_keys: List[str] = []
    for offset in range(default_months - 1, -1, -1):
        idx = total_index - offset
        y, m0 = divmod(idx, 12)
        month_keys.append(f"{y:04d}-{m0 + 1:02d}")

    first_y, first_m = map(int, month_keys[0].split("-"))
    last_day = calendar.monthrange(ref_year, ref_month)[1]
    window_start = datetime(first_y, first_m, 1, 0, 0, 0, tzinfo=timezone.utc)
    window_end = datetime(ref_year, ref_month, last_day, 23, 59, 59, 999999, tzinfo=timezone.utc)
    return month_keys, window_start, window_end
