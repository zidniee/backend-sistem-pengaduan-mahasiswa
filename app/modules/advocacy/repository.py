"""Async SQLAlchemy repository for Advocacy Management (Audiensi, Bank Isu & Agenda Parlemen)."""

from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import case, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from app.core.exceptions import NotFoundException
from app.modules.advocacy.models import (
    AgendaParlemen,
    Audiensi,
    AudiensiAspirasi,
    RekomendasiIsu,
    StatusAgendaParlemen,
    StatusAudiensi,
    StatusRekomendasiIsu,
)
from app.modules.aspirations.models import Aspirasi, Kategori, UrgensiAspirasi
from app.modules.master.models import UnitTujuan
from app.modules.master.query_helpers import (
    build_target_unit_condition,
    build_target_unit_grouping,
)
from app.modules.users.models import Pengguna


class AdvocacyRepository:
    """Data access layer for `audiensi` and `audiensi_aspirasi` pivot synchronization."""

    @staticmethod
    def _audience_load_options():
        return (
            selectinload(Audiensi.pimpinan),
            selectinload(Audiensi.aspirasi_links).selectinload(AudiensiAspirasi.aspirasi),
        )

    @classmethod
    async def list_audiences(
        cls,
        session: AsyncSession,
        *,
        search: Optional[str],
        status: Optional[StatusAudiensi],
        unit_tujuan: Optional[Any],
        date_from: Optional[date],
        date_to: Optional[date],
        page: int,
        limit: int,
    ) -> Tuple[List[Audiensi], int]:
        conditions: list[Any] = [Audiensi.deleted_at.is_(None)]
        if search and search.strip():
            term = f"%{search.strip()}%"
            conditions.append(
                or_(
                    Audiensi.judul.ilike(term),
                    Audiensi.lokasi.ilike(term),
                    Audiensi.unit_tujuan.ilike(term),
                    Audiensi.ringkasan.ilike(term),
                )
            )
        if status is not None:
            conditions.append(Audiensi.status == status)
        if unit_tujuan is not None:
            unit_cond = build_target_unit_condition(
                Audiensi.unit_tujuan_id,
                Audiensi.unit_tujuan,
                unit_tujuan,
            )
            if unit_cond is not None:
                conditions.append(unit_cond)
        if date_from is not None:
            conditions.append(Audiensi.tanggal >= date_from)
        if date_to is not None:
            conditions.append(Audiensi.tanggal <= date_to)

        total_items = int(
            (await session.execute(select(func.count(Audiensi.id)).where(*conditions))).scalar_one()
            or 0
        )
        if total_items == 0:
            return [], 0

        stmt = (
            select(Audiensi)
            .options(*cls._audience_load_options())
            .where(*conditions)
            .order_by(Audiensi.tanggal.desc(), Audiensi.id.desc())
            .offset((page - 1) * limit)
            .limit(limit)
        )
        rows = list((await session.execute(stmt)).scalars().all())
        return rows, total_items

    @classmethod
    async def get_audience_by_id(
        cls,
        session: AsyncSession,
        audience_id: int,
    ) -> Optional[Audiensi]:
        stmt = (
            select(Audiensi)
            .options(*cls._audience_load_options())
            .where(Audiensi.id == audience_id, Audiensi.deleted_at.is_(None))
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def get_user_by_id(
        session: AsyncSession,
        user_id: int,
    ) -> Optional[Pengguna]:
        stmt = (
            select(Pengguna)
            .options(selectinload(Pengguna.profil_pengurus))
            .where(
                Pengguna.id == user_id,
                Pengguna.deleted_at.is_(None),
            )
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def resolve_aspirations_for_links(
        session: AsyncSession,
        *,
        aspirasi_ids: List[int],
        ticket_codes: List[str],
    ) -> List[int]:
        """Deduplicate and validate requested aspiration IDs & ticket codes (non-deleted only)."""
        unique_ids: list[int] = list(dict.fromkeys(int(aid) for aid in aspirasi_ids))
        unique_codes: list[str] = list(
            dict.fromkeys(code.strip().upper() for code in ticket_codes if code and code.strip())
        )
        if not unique_ids and not unique_codes:
            return []

        predicates: list[Any] = []
        if unique_ids:
            predicates.append(Aspirasi.id.in_(unique_ids))
        if unique_codes:
            predicates.append(Aspirasi.kode_pelacakan.in_(unique_codes))

        stmt = select(Aspirasi.id, Aspirasi.kode_pelacakan).where(
            Aspirasi.deleted_at.is_(None),
            or_(*predicates),
        )
        rows = (await session.execute(stmt)).all()
        by_id = {int(r[0]): str(r[1]) for r in rows}
        by_code = {str(r[1]).upper(): int(r[0]) for r in rows}

        missing_ids = [aid for aid in unique_ids if aid not in by_id]
        missing_codes = [code for code in unique_codes if code not in by_code]
        if missing_ids or missing_codes:
            raise NotFoundException(
                message="Satu atau lebih aspirasi yang ditautkan tidak ditemukan atau telah dihapus.",
                code="ASPIRATION_NOT_FOUND",
                details={
                    "missing_aspirasi_ids": missing_ids,
                    "missing_ticket_codes": missing_codes,
                },
            )

        ordered_resolved: list[int] = []
        seen: set[int] = set()
        for aid in unique_ids:
            if aid not in seen:
                seen.add(aid)
                ordered_resolved.append(aid)
        for code in unique_codes:
            resolved_id = by_code[code]
            if resolved_id not in seen:
                seen.add(resolved_id)
                ordered_resolved.append(resolved_id)
        return ordered_resolved

    @staticmethod
    async def sync_audience_aspirations(
        session: AsyncSession,
        *,
        audience_id: int,
        target_aspiration_ids: List[int],
    ) -> None:
        """Idempotently synchronize `audiensi_aspirasi` pivot rows without duplicate inserts."""
        existing_rows = (
            await session.execute(
                select(AudiensiAspirasi.aspirasi_id).where(
                    AudiensiAspirasi.audiensi_id == audience_id
                )
            )
        ).scalars().all()
        existing_set = {int(x) for x in existing_rows}
        target_set = {int(x) for x in target_aspiration_ids}

        to_delete = existing_set - target_set
        if to_delete:
            await session.execute(
                delete(AudiensiAspirasi).where(
                    AudiensiAspirasi.audiensi_id == audience_id,
                    AudiensiAspirasi.aspirasi_id.in_(list(to_delete)),
                )
            )

        for aid in target_aspiration_ids:
            if aid not in existing_set:
                session.add(AudiensiAspirasi(audiensi_id=audience_id, aspirasi_id=aid))
        await session.flush()

    @staticmethod
    def create_audience(
        session: AsyncSession,
        *,
        judul: str,
        tanggal: date,
        waktu_label: Optional[str],
        lokasi: Optional[str],
        unit_tujuan_id: Optional[int] = None,
        unit_tujuan: str,
        pimpinan_id: Optional[int],
        status: StatusAudiensi,
        ringkasan: Optional[str],
        hasil: Optional[str],
    ) -> Audiensi:
        row = Audiensi(
            judul=judul,
            tanggal=tanggal,
            waktu_label=waktu_label,
            lokasi=lokasi,
            unit_tujuan_id=unit_tujuan_id,
            unit_tujuan=unit_tujuan,
            pimpinan_id=pimpinan_id,
            status=status,
            ringkasan=ringkasan,
            hasil=hasil,
        )
        session.add(row)
        return row

    @staticmethod
    def mark_soft_deleted(row: Any, *, now_utc: datetime) -> None:
        row.deleted_at = now_utc.astimezone(timezone.utc)

    # -----------------------------------------------------------------------
    # Stage 3: Rekomendasi Isu & Pemetaan Isu (Zero PII)
    # -----------------------------------------------------------------------

    @staticmethod
    def _issue_load_options():
        return (
            selectinload(RekomendasiIsu.kategori),
            selectinload(RekomendasiIsu.dibuat_oleh),
        )

    @staticmethod
    async def get_active_category_by_id(
        session: AsyncSession,
        category_id: int,
    ) -> Optional[Kategori]:
        stmt = select(Kategori).where(
            Kategori.id == category_id,
            Kategori.is_active.is_(True),
            Kategori.deleted_at.is_(None),
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def get_issue_by_code_any_state(
        session: AsyncSession,
        kode: str,
    ) -> Optional[RekomendasiIsu]:
        """Lookup issue code case-insensitively including soft-deleted rows for DB uniqueness check."""
        cleaned = kode.strip().lower()
        stmt = select(RekomendasiIsu).where(func.lower(RekomendasiIsu.kode) == cleaned)
        return (await session.execute(stmt)).scalar_one_or_none()

    @classmethod
    async def get_issue_by_id(
        cls,
        session: AsyncSession,
        issue_id: int,
    ) -> Optional[RekomendasiIsu]:
        stmt = (
            select(RekomendasiIsu)
            .options(*cls._issue_load_options())
            .execution_options(populate_existing=True)
            .where(RekomendasiIsu.id == issue_id, RekomendasiIsu.deleted_at.is_(None))
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @classmethod
    async def list_issues(
        cls,
        session: AsyncSession,
        *,
        search: Optional[str],
        kategori_id: Optional[int],
        urgensi: Optional[UrgensiAspirasi],
        unit_tujuan: Optional[Any],
        cakupan_kampus: Optional[str],
        status: Optional[StatusRekomendasiIsu],
        page: int,
        limit: int,
    ) -> Tuple[List[RekomendasiIsu], int]:
        conditions: list[Any] = [RekomendasiIsu.deleted_at.is_(None)]
        if search and search.strip():
            term = f"%{search.strip()}%"
            conditions.append(
                or_(
                    RekomendasiIsu.kode.ilike(term),
                    RekomendasiIsu.judul.ilike(term),
                    RekomendasiIsu.cakupan_kampus.ilike(term),
                    RekomendasiIsu.isi_rekomendasi.ilike(term),
                )
            )
        if kategori_id is not None:
            conditions.append(RekomendasiIsu.kategori_id == kategori_id)
        if urgensi is not None:
            conditions.append(RekomendasiIsu.urgensi == urgensi)
        if unit_tujuan is not None:
            unit_cond = build_target_unit_condition(
                RekomendasiIsu.unit_tujuan_id,
                RekomendasiIsu.unit_tujuan,
                unit_tujuan,
            )
            if unit_cond is not None:
                conditions.append(unit_cond)
        if cakupan_kampus and cakupan_kampus.strip():
            conditions.append(RekomendasiIsu.cakupan_kampus.ilike(f"%{cakupan_kampus.strip()}%"))
        if status is not None:
            conditions.append(RekomendasiIsu.status == status)

        total_items = int(
            (await session.execute(select(func.count(RekomendasiIsu.id)).where(*conditions))).scalar_one()
            or 0
        )
        if total_items == 0:
            return [], 0

        stmt = (
            select(RekomendasiIsu)
            .options(*cls._issue_load_options())
            .where(*conditions)
            .order_by(RekomendasiIsu.created_at.desc(), RekomendasiIsu.id.desc())
            .offset((page - 1) * limit)
            .limit(limit)
        )
        rows = list((await session.execute(stmt)).scalars().all())
        return rows, total_items

    @staticmethod
    def create_issue(
        session: AsyncSession,
        *,
        kode: str,
        judul: str,
        kategori_id: int,
        cakupan_kampus: str,
        unit_tujuan_id: Optional[int] = None,
        unit_tujuan: str,
        urgensi: UrgensiAspirasi,
        status: StatusRekomendasiIsu,
        isi_rekomendasi: str,
        dibuat_oleh_id: Optional[int],
    ) -> RekomendasiIsu:
        row = RekomendasiIsu(
            kode=kode,
            judul=judul,
            kategori_id=kategori_id,
            cakupan_kampus=cakupan_kampus,
            unit_tujuan_id=unit_tujuan_id,
            unit_tujuan=unit_tujuan,
            urgensi=urgensi,
            status=status,
            isi_rekomendasi=isi_rekomendasi,
            dibuat_oleh_id=dibuat_oleh_id,
        )
        session.add(row)
        return row

    @staticmethod
    async def get_recommendation_status_counts(
        session: AsyncSession,
        ctx: Any,
    ) -> Dict[str, int]:
        """Count active `rekomendasi_isu` rows grouped by lifecycle status."""
        from app.modules.reports.repository import ReportsRepository

        rec_conds = ReportsRepository._recommendation_conditions(
            ctx,
            start_utc=ctx.period_start_utc,
            end_utc=ctx.period_end_utc,
        )
        rows = (
            await session.execute(
                select(
                    RekomendasiIsu.status.label("status"),
                    func.count(RekomendasiIsu.id).label("total"),
                )
                .where(*rec_conds)
                .group_by(RekomendasiIsu.status)
            )
        ).mappings().all()
        counts = {m.value: 0 for m in StatusRekomendasiIsu}
        for r in rows:
            st = r["status"].value if hasattr(r["status"], "value") else str(r["status"])
            counts[st] = int(r["total"] or 0)
        return counts

    @staticmethod
    async def get_issue_domain_clusters(
        session: AsyncSession,
        ctx: Any,
    ) -> List[Dict[str, Any]]:
        """Build privacy-safe issue clusters `(kategori_id, unit_tujuan, urgensi)` with linked recommendations."""
        from app.modules.reports.repository import ReportsRepository

        asp_conds = ReportsRepository._aspirasi_conditions(
            ctx,
            start_utc=ctx.period_start_utc,
            end_utc=ctx.period_end_utc,
        )
        rec_conds = ReportsRepository._recommendation_conditions(
            ctx,
            start_utc=ctx.period_start_utc,
            end_utc=ctx.period_end_utc,
        )

        asp_unit_label, asp_unit_group_cols = build_target_unit_grouping(
            Aspirasi.unit_tujuan_id,
            Aspirasi.unit_tujuan,
        )
        cluster_rows = (
            await session.execute(
                select(
                    Aspirasi.kategori_id.label("kategori_id"),
                    func.coalesce(Kategori.nama, "Belum Dikategorikan").label("kategori_nama"),
                    Aspirasi.unit_tujuan_id.label("unit_tujuan_id"),
                    asp_unit_label.label("unit_tujuan"),
                    Aspirasi.urgensi.label("urgensi"),
                    func.count(Aspirasi.id).label("jumlah_aspirasi"),
                )
                .select_from(Aspirasi)
                .outerjoin(Kategori, Aspirasi.kategori_id == Kategori.id)
                .outerjoin(UnitTujuan, Aspirasi.unit_tujuan_id == UnitTujuan.id)
                .where(*asp_conds)
                .group_by(
                    Aspirasi.kategori_id,
                    Kategori.nama,
                    *asp_unit_group_cols,
                    Aspirasi.urgensi,
                )
                .order_by(
                    func.count(Aspirasi.id).desc(),
                    Kategori.nama.asc(),
                    Aspirasi.urgensi.asc(),
                )
            )
        ).mappings().all()

        unit_rec_alias = aliased(UnitTujuan)
        rec_unit_label = func.coalesce(
            unit_rec_alias.nama,
            RekomendasiIsu.unit_tujuan,
            "Belum Ditentukan",
        ).label("unit_tujuan")
        rec_rows = (
            await session.execute(
                select(
                    RekomendasiIsu.id,
                    RekomendasiIsu.kode,
                    RekomendasiIsu.judul,
                    RekomendasiIsu.kategori_id,
                    func.coalesce(Kategori.nama, "Belum Dikategorikan").label("kategori_nama"),
                    RekomendasiIsu.unit_tujuan_id.label("unit_tujuan_id"),
                    rec_unit_label,
                    RekomendasiIsu.urgensi,
                    RekomendasiIsu.cakupan_kampus,
                    RekomendasiIsu.status,
                )
                .select_from(RekomendasiIsu)
                .outerjoin(Kategori, RekomendasiIsu.kategori_id == Kategori.id)
                .outerjoin(unit_rec_alias, RekomendasiIsu.unit_tujuan_id == unit_rec_alias.id)
                .where(*rec_conds)
                .order_by(RekomendasiIsu.created_at.desc(), RekomendasiIsu.id.desc())
            )
        ).mappings().all()

        unit_rows = (
            await session.execute(
                select(UnitTujuan.id, UnitTujuan.nama, UnitTujuan.ml_class_label)
            )
        ).all()
        unit_name_to_id: Dict[str, int] = {}
        for row in unit_rows:
            if row.nama:
                unit_name_to_id[str(row.nama).strip().lower()] = int(row.id)
            if row.ml_class_label:
                unit_name_to_id.setdefault(str(row.ml_class_label).strip().lower(), int(row.id))

        def _cluster_unit_key(unit_id: Any, unit_name: str) -> str:
            if unit_id is not None:
                return f"id:{int(unit_id)}"
            resolved_id = unit_name_to_id.get(unit_name.strip().lower())
            if resolved_id is not None:
                return f"id:{resolved_id}"
            return f"str:{unit_name}"

        rec_by_cluster: Dict[Tuple[Optional[int], str, str], List[Dict[str, Any]]] = defaultdict(list)
        for rec in rec_rows:
            urg_str = rec["urgensi"].value if hasattr(rec["urgensi"], "value") else str(rec["urgensi"])
            st_str = rec["status"].value if hasattr(rec["status"], "value") else str(rec["status"])
            unit_name = str(rec["unit_tujuan"])
            key = (
                int(rec["kategori_id"]) if rec["kategori_id"] is not None else None,
                _cluster_unit_key(rec["unit_tujuan_id"], unit_name),
                urg_str,
            )
            rec_by_cluster[key].append(
                {
                    "id": int(rec["id"]),
                    "kode": str(rec["kode"]),
                    "judul": str(rec["judul"]),
                    "cakupan_kampus": str(rec["cakupan_kampus"]),
                    "status": st_str,
                    "kategori_nama": str(rec["kategori_nama"]),
                    "unit_tujuan": unit_name,
                }
            )

        clusters: List[Dict[str, Any]] = []
        seen_keys: set[Tuple[Optional[int], str, str]] = set()
        filter_by_rec_status = ctx.recommendation_status is not None

        for cl in cluster_rows:
            kat_id = int(cl["kategori_id"]) if cl["kategori_id"] is not None else None
            unit_str = str(cl["unit_tujuan"])
            urg_str = cl["urgensi"].value if hasattr(cl["urgensi"], "value") else str(cl["urgensi"])
            key = (kat_id, _cluster_unit_key(cl["unit_tujuan_id"], unit_str), urg_str)
            linked_recs = rec_by_cluster.get(key, [])
            if filter_by_rec_status and not linked_recs:
                continue
            seen_keys.add(key)
            clusters.append(
                {
                    "kategori_id": kat_id,
                    "kategori_nama": str(cl["kategori_nama"]),
                    "unit_tujuan": unit_str,
                    "urgensi": urg_str,
                    "jumlah_aspirasi": int(cl["jumlah_aspirasi"] or 0),
                    "rekomendasi_terkait": [
                        {
                            "id": r["id"],
                            "kode": r["kode"],
                            "judul": r["judul"],
                            "cakupan_kampus": r["cakupan_kampus"],
                            "status": r["status"],
                        }
                        for r in linked_recs
                    ],
                }
            )

        # Include recommendation-only clusters not yet paired with matching aspiration rows (e.g. proactive policy)
        for key, linked_recs in rec_by_cluster.items():
            if key in seen_keys:
                continue
            kat_id, _unit_key, urg_str = key
            clusters.append(
                {
                    "kategori_id": kat_id,
                    "kategori_nama": linked_recs[0]["kategori_nama"],
                    "unit_tujuan": linked_recs[0]["unit_tujuan"],
                    "urgensi": urg_str,
                    "jumlah_aspirasi": 0,
                    "rekomendasi_terkait": [
                        {
                            "id": r["id"],
                            "kode": r["kode"],
                            "judul": r["judul"],
                            "cakupan_kampus": r["cakupan_kampus"],
                            "status": r["status"],
                        }
                        for r in linked_recs
                    ],
                }
            )
        return clusters

    # -----------------------------------------------------------------------
    # Stage 4: Agenda Parlemen (`agenda_parlemen`)
    # -----------------------------------------------------------------------

    @staticmethod
    async def get_agenda_by_id(
        session: AsyncSession,
        agenda_id: int,
    ) -> Optional[AgendaParlemen]:
        stmt = (
            select(AgendaParlemen)
            .execution_options(populate_existing=True)
            .where(AgendaParlemen.id == agenda_id, AgendaParlemen.deleted_at.is_(None))
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def list_agendas(
        session: AsyncSession,
        *,
        search: Optional[str],
        jenis: Optional[str],
        status: Optional[StatusAgendaParlemen],
        date_from: Optional[date],
        date_to: Optional[date],
        page: int,
        limit: int,
    ) -> Tuple[List[AgendaParlemen], int]:
        conditions: list[Any] = [AgendaParlemen.deleted_at.is_(None)]
        if search and search.strip():
            term = f"%{search.strip()}%"
            conditions.append(
                or_(
                    AgendaParlemen.judul.ilike(term),
                    AgendaParlemen.jenis.ilike(term),
                    AgendaParlemen.lokasi.ilike(term),
                    AgendaParlemen.penyelenggara.ilike(term),
                )
            )
        if jenis and jenis.strip():
            conditions.append(func.lower(AgendaParlemen.jenis) == jenis.strip().lower())
        if status is not None:
            conditions.append(AgendaParlemen.status == status)
        if date_from is not None:
            conditions.append(AgendaParlemen.tanggal >= date_from)
        if date_to is not None:
            conditions.append(AgendaParlemen.tanggal <= date_to)

        total_items = int(
            (await session.execute(select(func.count(AgendaParlemen.id)).where(*conditions))).scalar_one()
            or 0
        )
        if total_items == 0:
            return [], 0

        stmt = (
            select(AgendaParlemen)
            .where(*conditions)
            .order_by(AgendaParlemen.tanggal.desc(), AgendaParlemen.id.desc())
            .offset((page - 1) * limit)
            .limit(limit)
        )
        rows = list((await session.execute(stmt)).scalars().all())
        return rows, total_items

    @staticmethod
    def create_agenda(
        session: AsyncSession,
        *,
        judul: str,
        jenis: str,
        tanggal: date,
        waktu_label: Optional[str],
        lokasi: Optional[str],
        penyelenggara: Optional[str],
        status: StatusAgendaParlemen,
    ) -> AgendaParlemen:
        row = AgendaParlemen(
            judul=judul,
            jenis=jenis,
            tanggal=tanggal,
            waktu_label=waktu_label,
            lokasi=lokasi,
            penyelenggara=penyelenggara,
            status=status,
        )
        session.add(row)
        return row
