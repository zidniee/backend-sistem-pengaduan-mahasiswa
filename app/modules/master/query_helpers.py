"""Shared SQLAlchemy filter & MySQL 8 ONLY_FULL_GROUP_BY grouping helpers for `unit_tujuan`."""

from dataclasses import dataclass
from typing import Any, Optional, Tuple

from sqlalchemy import and_, case, func, or_

from app.modules.master.models import UnitTujuan


@dataclass(frozen=True)
class TargetUnitFilterSpec:
    """Resolved target-unit filter supporting both relational ID and legacy snapshot names."""

    unit_tujuan_id: Optional[int]
    label: str
    match_names: Tuple[str, ...]


def build_target_unit_filter_spec(
    unit_row: Optional[UnitTujuan],
    raw_unit: Optional[str],
) -> Optional[TargetUnitFilterSpec]:
    """Build a normalized filter specification from a resolved DB row or raw unit string."""
    if unit_row is not None:
        raw_candidates = (unit_row.nama, unit_row.ml_class_label)
        match_names = tuple(
            dict.fromkeys(val.strip().lower() for val in raw_candidates if val and val.strip())
        )
        return TargetUnitFilterSpec(
            unit_tujuan_id=int(unit_row.id),
            label=unit_row.nama,
            match_names=match_names,
        )
    if raw_unit is None:
        return None
    cleaned = raw_unit.strip()
    if not cleaned or cleaned.lower() == "all":
        return None
    return TargetUnitFilterSpec(
        unit_tujuan_id=None,
        label=cleaned,
        match_names=(cleaned.lower(),),
    )


def build_target_unit_condition(
    id_column: Any,
    text_column: Any,
    filter_value: Optional[Any],
) -> Any:
    """Build SQL predicate matching FK `unit_tujuan_id` first, with snapshot fallback for unbackfilled rows."""
    if filter_value is None:
        return None
    if isinstance(filter_value, TargetUnitFilterSpec):
        if filter_value.unit_tujuan_id is not None:
            return or_(
                id_column == filter_value.unit_tujuan_id,
                and_(
                    id_column.is_(None),
                    func.lower(text_column).in_(filter_value.match_names),
                ),
            )
        return func.lower(text_column).in_(filter_value.match_names)
    return text_column == str(filter_value)


def build_target_unit_grouping(
    id_column: Any,
    text_column: Any,
    *,
    unit_alias: Any = UnitTujuan,
    fallback_label: str = "Belum Ditentukan",
) -> Tuple[Any, Tuple[Any, ...]]:
    """Return `(label_expr, group_by_columns)` grouping across time by relational FK `unit_tujuan_id`.

    For rows with a non-null `unit_tujuan_id`, `legacy_snapshot_expr` evaluates to `NULL` so rows
    recorded before and after a master `nama` rename collapse deterministically into one bucket
    while staying compatible with MySQL 8 `ONLY_FULL_GROUP_BY`.
    """
    legacy_snapshot_expr = case((id_column.is_(None), text_column), else_=None)
    label_expr = func.coalesce(unit_alias.nama, func.max(text_column), fallback_label)
    return label_expr, (id_column, unit_alias.nama, legacy_snapshot_expr)
