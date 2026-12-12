from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.advocacy.models import Audiensi, RekomendasiIsu
from app.modules.aspirations.models import Aspirasi, Kategori
from app.modules.classification.models import PrediksiML, RiwayatValidasiKlasifikasi
from app.modules.master.models import Fakultas, LokasiKejadian, ProgramStudi, UnitTujuan
from app.modules.users.models import ProfilMahasiswa


def _escape_like_pattern(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _build_order_clauses(
    column_map: Dict[str, Any],
    id_column: Any,
    sort_by: str,
    sort_order: str,
) -> list[Any]:
    col = column_map[sort_by]
    primary = col.desc() if sort_order == "desc" else col.asc()
    if col is id_column:
        return [primary]
    tie_breaker = id_column.desc() if sort_order == "desc" else id_column.asc()
    return [primary, tie_breaker]


class MasterDataRepository:
    """Async SQLAlchemy repository for public metadata reads and permission-guarded master CRUD."""

    # -----------------------------------------------------------------------
    # Public Read-Only Metadata Queries (/api/v1/meta/*)
    # -----------------------------------------------------------------------

    @staticmethod
    async def list_public_faculties(session: AsyncSession) -> List[Fakultas]:
        stmt = (
            select(Fakultas)
            .where(
                Fakultas.is_active.is_(True),
                Fakultas.deleted_at.is_(None),
            )
            .order_by(Fakultas.id.asc())
        )
        return list((await session.execute(stmt)).scalars().all())

    @staticmethod
    async def list_public_study_programs(
        session: AsyncSession,
        *,
        fakultas_id: Optional[int] = None,
    ) -> List[ProgramStudi]:
        conditions = [
            ProgramStudi.is_active.is_(True),
            ProgramStudi.deleted_at.is_(None),
            Fakultas.is_active.is_(True),
            Fakultas.deleted_at.is_(None),
        ]
        if fakultas_id is not None:
            conditions.append(ProgramStudi.fakultas_id == fakultas_id)

        stmt = (
            select(ProgramStudi)
            .join(Fakultas, ProgramStudi.fakultas_id == Fakultas.id)
            .where(*conditions)
            .order_by(ProgramStudi.id.asc())
        )
        return list((await session.execute(stmt)).scalars().all())

    @staticmethod
    async def list_public_locations(session: AsyncSession) -> List[LokasiKejadian]:
        stmt = (
            select(LokasiKejadian)
            .where(
                LokasiKejadian.is_active.is_(True),
                LokasiKejadian.deleted_at.is_(None),
            )
            .order_by(
                LokasiKejadian.nama_gedung.asc(),
                LokasiKejadian.lantai.asc(),
                LokasiKejadian.id.asc(),
            )
        )
        return list((await session.execute(stmt)).scalars().all())

    @staticmethod
    async def list_active_target_units(session: AsyncSession) -> List[UnitTujuan]:
        stmt = (
            select(UnitTujuan)
            .where(
                UnitTujuan.is_active.is_(True),
                UnitTujuan.deleted_at.is_(None),
            )
            .order_by(UnitTujuan.nama.asc(), UnitTujuan.id.asc())
        )
        return list((await session.execute(stmt)).scalars().all())

    # -----------------------------------------------------------------------
    # Fakultas CRUD Helpers
    # -----------------------------------------------------------------------

    _FACULTY_SORT_MAP: Dict[str, Any] = {
        "id": Fakultas.id,
        "kode": Fakultas.kode,
        "nama": Fakultas.nama,
        "is_active": Fakultas.is_active,
        "created_at": Fakultas.created_at,
        "updated_at": Fakultas.updated_at,
    }

    @classmethod
    async def list_faculties(
        cls,
        session: AsyncSession,
        *,
        page: int,
        limit: int,
        search: Optional[str] = None,
        is_active: Optional[bool] = None,
        include_deleted: bool = False,
        sort_by: str = "id",
        sort_order: str = "asc",
    ) -> Tuple[List[Fakultas], int]:
        conditions: list[Any] = []
        if not include_deleted:
            conditions.append(Fakultas.deleted_at.is_(None))
        if is_active is not None:
            conditions.append(Fakultas.is_active.is_(is_active))
        if search and search.strip():
            pattern = f"%{_escape_like_pattern(search.strip().lower())}%"
            conditions.append(
                or_(
                    func.lower(Fakultas.nama).like(pattern, escape="\\"),
                    func.lower(Fakultas.kode).like(pattern, escape="\\"),
                )
            )

        count_stmt = select(func.count(Fakultas.id)).where(*conditions)
        total_items = int((await session.execute(count_stmt)).scalar_one() or 0)

        order_clauses = _build_order_clauses(
            cls._FACULTY_SORT_MAP,
            Fakultas.id,
            sort_by,
            sort_order,
        )
        items_stmt = (
            select(Fakultas)
            .where(*conditions)
            .order_by(*order_clauses)
            .offset((page - 1) * limit)
            .limit(limit)
        )
        items = list((await session.execute(items_stmt)).scalars().all())
        return items, total_items

    @staticmethod
    async def get_faculty_by_id(
        session: AsyncSession,
        faculty_id: int,
        *,
        include_deleted: bool = False,
    ) -> Optional[Fakultas]:
        conditions = [Fakultas.id == faculty_id]
        if not include_deleted:
            conditions.append(Fakultas.deleted_at.is_(None))
        stmt = select(Fakultas).where(*conditions)
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def faculty_exists_by_nama(
        session: AsyncSession,
        nama: str,
        *,
        exclude_id: Optional[int] = None,
    ) -> bool:
        conditions = [func.lower(Fakultas.nama) == nama.strip().lower()]
        if exclude_id is not None:
            conditions.append(Fakultas.id != exclude_id)
        stmt = select(func.count(Fakultas.id)).where(*conditions)
        return int((await session.execute(stmt)).scalar_one() or 0) > 0

    @staticmethod
    async def faculty_exists_by_kode(
        session: AsyncSession,
        kode: str,
        *,
        exclude_id: Optional[int] = None,
    ) -> bool:
        conditions = [func.lower(Fakultas.kode) == kode.strip().lower()]
        if exclude_id is not None:
            conditions.append(Fakultas.id != exclude_id)
        stmt = select(func.count(Fakultas.id)).where(*conditions)
        return int((await session.execute(stmt)).scalar_one() or 0) > 0

    @staticmethod
    async def count_faculty_references(
        session: AsyncSession,
        faculty_id: int,
    ) -> Dict[str, int]:
        prodi_count = int(
            (
                await session.execute(
                    select(func.count(ProgramStudi.id)).where(
                        ProgramStudi.fakultas_id == faculty_id,
                        ProgramStudi.deleted_at.is_(None),
                    )
                )
            ).scalar_one()
            or 0
        )
        aspirasi_count = int(
            (
                await session.execute(
                    select(func.count(Aspirasi.id)).where(Aspirasi.fakultas_id == faculty_id)
                )
            ).scalar_one()
            or 0
        )
        profil_count = int(
            (
                await session.execute(
                    select(func.count(ProfilMahasiswa.pengguna_id)).where(
                        ProfilMahasiswa.fakultas_id == faculty_id
                    )
                )
            ).scalar_one()
            or 0
        )
        return {
            "program_studi": prodi_count,
            "aspirasi": aspirasi_count,
            "profil_mahasiswa": profil_count,
        }

    # -----------------------------------------------------------------------
    # Program Studi CRUD Helpers
    # -----------------------------------------------------------------------

    _STUDY_PROGRAM_SORT_MAP: Dict[str, Any] = {
        "id": ProgramStudi.id,
        "fakultas_id": ProgramStudi.fakultas_id,
        "kode": ProgramStudi.kode,
        "nama": ProgramStudi.nama,
        "jenjang": ProgramStudi.jenjang,
        "is_active": ProgramStudi.is_active,
        "created_at": ProgramStudi.created_at,
        "updated_at": ProgramStudi.updated_at,
    }

    @classmethod
    async def list_study_programs(
        cls,
        session: AsyncSession,
        *,
        page: int,
        limit: int,
        search: Optional[str] = None,
        fakultas_id: Optional[int] = None,
        jenjang: Optional[str] = None,
        is_active: Optional[bool] = None,
        include_deleted: bool = False,
        sort_by: str = "id",
        sort_order: str = "asc",
    ) -> Tuple[List[ProgramStudi], int]:
        conditions: list[Any] = []
        if not include_deleted:
            conditions.append(ProgramStudi.deleted_at.is_(None))
        if fakultas_id is not None:
            conditions.append(ProgramStudi.fakultas_id == fakultas_id)
        if jenjang is not None and jenjang.strip():
            conditions.append(func.lower(ProgramStudi.jenjang) == jenjang.strip().lower())
        if is_active is not None:
            conditions.append(ProgramStudi.is_active.is_(is_active))
        if search and search.strip():
            pattern = f"%{_escape_like_pattern(search.strip().lower())}%"
            conditions.append(
                or_(
                    func.lower(ProgramStudi.nama).like(pattern, escape="\\"),
                    func.lower(ProgramStudi.kode).like(pattern, escape="\\"),
                    func.lower(ProgramStudi.jenjang).like(pattern, escape="\\"),
                )
            )

        count_stmt = select(func.count(ProgramStudi.id)).where(*conditions)
        total_items = int((await session.execute(count_stmt)).scalar_one() or 0)

        order_clauses = _build_order_clauses(
            cls._STUDY_PROGRAM_SORT_MAP,
            ProgramStudi.id,
            sort_by,
            sort_order,
        )
        items_stmt = (
            select(ProgramStudi)
            .options(selectinload(ProgramStudi.fakultas))
            .where(*conditions)
            .order_by(*order_clauses)
            .offset((page - 1) * limit)
            .limit(limit)
        )
        items = list((await session.execute(items_stmt)).scalars().all())
        return items, total_items

    @staticmethod
    async def get_study_program_by_id(
        session: AsyncSession,
        study_program_id: int,
        *,
        include_deleted: bool = False,
    ) -> Optional[ProgramStudi]:
        conditions = [ProgramStudi.id == study_program_id]
        if not include_deleted:
            conditions.append(ProgramStudi.deleted_at.is_(None))
        stmt = (
            select(ProgramStudi)
            .options(selectinload(ProgramStudi.fakultas))
            .where(*conditions)
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def study_program_exists_by_kode(
        session: AsyncSession,
        kode: str,
        *,
        exclude_id: Optional[int] = None,
    ) -> bool:
        conditions = [func.lower(ProgramStudi.kode) == kode.strip().lower()]
        if exclude_id is not None:
            conditions.append(ProgramStudi.id != exclude_id)
        stmt = select(func.count(ProgramStudi.id)).where(*conditions)
        return int((await session.execute(stmt)).scalar_one() or 0) > 0

    @staticmethod
    async def study_program_exists_by_identity(
        session: AsyncSession,
        *,
        fakultas_id: int,
        nama: str,
        jenjang: str,
        exclude_id: Optional[int] = None,
    ) -> bool:
        conditions = [
            ProgramStudi.fakultas_id == fakultas_id,
            func.lower(ProgramStudi.nama) == nama.strip().lower(),
            func.lower(ProgramStudi.jenjang) == jenjang.strip().lower(),
        ]
        if exclude_id is not None:
            conditions.append(ProgramStudi.id != exclude_id)
        stmt = select(func.count(ProgramStudi.id)).where(*conditions)
        return int((await session.execute(stmt)).scalar_one() or 0) > 0

    @staticmethod
    async def count_study_program_references(
        session: AsyncSession,
        study_program_id: int,
    ) -> Dict[str, int]:
        aspirasi_count = int(
            (
                await session.execute(
                    select(func.count(Aspirasi.id)).where(
                        Aspirasi.program_studi_id == study_program_id
                    )
                )
            ).scalar_one()
            or 0
        )
        profil_count = int(
            (
                await session.execute(
                    select(func.count(ProfilMahasiswa.pengguna_id)).where(
                        ProfilMahasiswa.program_studi_id == study_program_id
                    )
                )
            ).scalar_one()
            or 0
        )
        return {
            "aspirasi": aspirasi_count,
            "profil_mahasiswa": profil_count,
        }

    # -----------------------------------------------------------------------
    # Lokasi Kejadian CRUD Helpers
    # -----------------------------------------------------------------------

    _LOCATION_SORT_MAP: Dict[str, Any] = {
        "id": LokasiKejadian.id,
        "nama_gedung": LokasiKejadian.nama_gedung,
        "lantai": LokasiKejadian.lantai,
        "is_active": LokasiKejadian.is_active,
        "created_at": LokasiKejadian.created_at,
        "updated_at": LokasiKejadian.updated_at,
    }

    @classmethod
    async def list_locations(
        cls,
        session: AsyncSession,
        *,
        page: int,
        limit: int,
        search: Optional[str] = None,
        is_active: Optional[bool] = None,
        include_deleted: bool = False,
        sort_by: str = "id",
        sort_order: str = "asc",
    ) -> Tuple[List[LokasiKejadian], int]:
        conditions: list[Any] = []
        if not include_deleted:
            conditions.append(LokasiKejadian.deleted_at.is_(None))
        if is_active is not None:
            conditions.append(LokasiKejadian.is_active.is_(is_active))
        if search and search.strip():
            pattern = f"%{_escape_like_pattern(search.strip().lower())}%"
            conditions.append(
                or_(
                    func.lower(LokasiKejadian.nama_gedung).like(pattern, escape="\\"),
                    func.lower(LokasiKejadian.lantai).like(pattern, escape="\\"),
                    func.lower(LokasiKejadian.keterangan).like(pattern, escape="\\"),
                )
            )

        count_stmt = select(func.count(LokasiKejadian.id)).where(*conditions)
        total_items = int((await session.execute(count_stmt)).scalar_one() or 0)

        order_clauses = _build_order_clauses(
            cls._LOCATION_SORT_MAP,
            LokasiKejadian.id,
            sort_by,
            sort_order,
        )
        items_stmt = (
            select(LokasiKejadian)
            .where(*conditions)
            .order_by(*order_clauses)
            .offset((page - 1) * limit)
            .limit(limit)
        )
        items = list((await session.execute(items_stmt)).scalars().all())
        return items, total_items

    @staticmethod
    async def get_location_by_id(
        session: AsyncSession,
        location_id: int,
        *,
        include_deleted: bool = False,
    ) -> Optional[LokasiKejadian]:
        conditions = [LokasiKejadian.id == location_id]
        if not include_deleted:
            conditions.append(LokasiKejadian.deleted_at.is_(None))
        stmt = select(LokasiKejadian).where(*conditions)
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def location_exists_by_building_floor(
        session: AsyncSession,
        *,
        nama_gedung: str,
        lantai: str,
        exclude_id: Optional[int] = None,
    ) -> bool:
        conditions = [
            func.lower(LokasiKejadian.nama_gedung) == nama_gedung.strip().lower(),
            func.lower(LokasiKejadian.lantai) == lantai.strip().lower(),
        ]
        if exclude_id is not None:
            conditions.append(LokasiKejadian.id != exclude_id)
        stmt = select(func.count(LokasiKejadian.id)).where(*conditions)
        return int((await session.execute(stmt)).scalar_one() or 0) > 0

    @staticmethod
    async def count_location_references(
        session: AsyncSession,
        location_id: int,
    ) -> Dict[str, int]:
        aspirasi_count = int(
            (
                await session.execute(
                    select(func.count(Aspirasi.id)).where(Aspirasi.lokasi_id == location_id)
                )
            ).scalar_one()
            or 0
        )
        return {"aspirasi": aspirasi_count}

    # -----------------------------------------------------------------------
    # Kategori Aspirasi CRUD Helpers
    # -----------------------------------------------------------------------

    _CATEGORY_SORT_MAP: Dict[str, Any] = {
        "id": Kategori.id,
        "nama": Kategori.nama,
        "target_sla_hari": Kategori.target_sla_hari,
        "is_active": Kategori.is_active,
        "created_at": Kategori.created_at,
        "updated_at": Kategori.updated_at,
    }

    @classmethod
    async def list_categories(
        cls,
        session: AsyncSession,
        *,
        page: int,
        limit: int,
        search: Optional[str] = None,
        is_active: Optional[bool] = None,
        include_deleted: bool = False,
        sort_by: str = "id",
        sort_order: str = "asc",
    ) -> Tuple[List[Kategori], int]:
        conditions: list[Any] = []
        if not include_deleted:
            conditions.append(Kategori.deleted_at.is_(None))
        if is_active is not None:
            conditions.append(Kategori.is_active.is_(is_active))
        if search and search.strip():
            pattern = f"%{_escape_like_pattern(search.strip().lower())}%"
            conditions.append(
                or_(
                    func.lower(Kategori.nama).like(pattern, escape="\\"),
                    func.lower(Kategori.deskripsi).like(pattern, escape="\\"),
                )
            )

        count_stmt = select(func.count(Kategori.id)).where(*conditions)
        total_items = int((await session.execute(count_stmt)).scalar_one() or 0)

        order_clauses = _build_order_clauses(
            cls._CATEGORY_SORT_MAP,
            Kategori.id,
            sort_by,
            sort_order,
        )
        items_stmt = (
            select(Kategori)
            .where(*conditions)
            .order_by(*order_clauses)
            .offset((page - 1) * limit)
            .limit(limit)
        )
        items = list((await session.execute(items_stmt)).scalars().all())
        return items, total_items

    @staticmethod
    async def get_category_by_id(
        session: AsyncSession,
        category_id: int,
        *,
        include_deleted: bool = False,
    ) -> Optional[Kategori]:
        conditions = [Kategori.id == category_id]
        if not include_deleted:
            conditions.append(Kategori.deleted_at.is_(None))
        stmt = select(Kategori).where(*conditions)
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def category_exists_by_nama(
        session: AsyncSession,
        nama: str,
        *,
        exclude_id: Optional[int] = None,
    ) -> bool:
        conditions = [func.lower(Kategori.nama) == nama.strip().lower()]
        if exclude_id is not None:
            conditions.append(Kategori.id != exclude_id)
        stmt = select(func.count(Kategori.id)).where(*conditions)
        return int((await session.execute(stmt)).scalar_one() or 0) > 0

    @staticmethod
    async def count_category_references(
        session: AsyncSession,
        category_id: int,
    ) -> Dict[str, int]:
        aspirasi_count = int(
            (
                await session.execute(
                    select(func.count(Aspirasi.id)).where(Aspirasi.kategori_id == category_id)
                )
            ).scalar_one()
            or 0
        )
        prediksi_count = int(
            (
                await session.execute(
                    select(func.count(PrediksiML.id)).where(
                        PrediksiML.prediksi_kategori_id == category_id
                    )
                )
            ).scalar_one()
            or 0
        )
        validasi_count = int(
            (
                await session.execute(
                    select(func.count(RiwayatValidasiKlasifikasi.id)).where(
                        or_(
                            RiwayatValidasiKlasifikasi.awal_kategori_id == category_id,
                            RiwayatValidasiKlasifikasi.final_kategori_id == category_id,
                        )
                    )
                )
            ).scalar_one()
            or 0
        )
        rekomendasi_count = int(
            (
                await session.execute(
                    select(func.count(RekomendasiIsu.id)).where(
                        RekomendasiIsu.kategori_id == category_id
                    )
                )
            ).scalar_one()
            or 0
        )
        return {
            "aspirasi": aspirasi_count,
            "prediksi_ml": prediksi_count,
            "riwayat_validasi_klasifikasi": validasi_count,
            "rekomendasi_isu": rekomendasi_count,
        }

    # -----------------------------------------------------------------------
    # Unit Tujuan CRUD Helpers
    # -----------------------------------------------------------------------

    _TARGET_UNIT_SORT_MAP: Dict[str, Any] = {
        "id": UnitTujuan.id,
        "kode": UnitTujuan.kode,
        "nama": UnitTujuan.nama,
        "is_active": UnitTujuan.is_active,
        "created_at": UnitTujuan.created_at,
        "updated_at": UnitTujuan.updated_at,
    }

    @classmethod
    async def list_target_units(
        cls,
        session: AsyncSession,
        *,
        page: int,
        limit: int,
        search: Optional[str] = None,
        is_active: Optional[bool] = None,
        include_deleted: bool = False,
        sort_by: str = "id",
        sort_order: str = "asc",
    ) -> Tuple[List[UnitTujuan], int]:
        conditions = []
        if not include_deleted:
            conditions.append(UnitTujuan.deleted_at.is_(None))
        if is_active is not None:
            conditions.append(UnitTujuan.is_active.is_(is_active))
        if search and search.strip():
            escaped = _escape_like_pattern(search.strip())
            term = f"%{escaped}%"
            conditions.append(
                or_(
                    UnitTujuan.kode.ilike(term, escape="\\"),
                    UnitTujuan.nama.ilike(term, escape="\\"),
                    UnitTujuan.deskripsi.ilike(term, escape="\\"),
                )
            )

        count_stmt = select(func.count(UnitTujuan.id)).where(*conditions)
        total_items = int((await session.execute(count_stmt)).scalar_one() or 0)

        order_clauses = _build_order_clauses(
            cls._TARGET_UNIT_SORT_MAP,
            UnitTujuan.id,
            sort_by,
            sort_order,
        )
        items_stmt = (
            select(UnitTujuan)
            .where(*conditions)
            .order_by(*order_clauses)
            .offset((page - 1) * limit)
            .limit(limit)
        )
        items = list((await session.execute(items_stmt)).scalars().all())
        return items, total_items

    @staticmethod
    async def get_target_unit_by_id(
        session: AsyncSession,
        target_unit_id: int,
        *,
        include_deleted: bool = False,
    ) -> Optional[UnitTujuan]:
        conditions = [UnitTujuan.id == target_unit_id]
        if not include_deleted:
            conditions.append(UnitTujuan.deleted_at.is_(None))
        stmt = select(UnitTujuan).where(*conditions)
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def target_unit_exists_by_kode(
        session: AsyncSession,
        kode: str,
        *,
        exclude_id: Optional[int] = None,
    ) -> bool:
        conditions = [func.lower(UnitTujuan.kode) == kode.strip().lower()]
        if exclude_id is not None:
            conditions.append(UnitTujuan.id != exclude_id)
        stmt = select(func.count(UnitTujuan.id)).where(*conditions)
        return int((await session.execute(stmt)).scalar_one() or 0) > 0

    @staticmethod
    async def target_unit_exists_by_nama(
        session: AsyncSession,
        nama: str,
        *,
        exclude_id: Optional[int] = None,
    ) -> bool:
        conditions = [func.lower(UnitTujuan.nama) == nama.strip().lower()]
        if exclude_id is not None:
            conditions.append(UnitTujuan.id != exclude_id)
        stmt = select(func.count(UnitTujuan.id)).where(*conditions)
        return int((await session.execute(stmt)).scalar_one() or 0) > 0

    @staticmethod
    async def count_target_unit_references(
        session: AsyncSession,
        target_unit: UnitTujuan,
    ) -> Dict[str, int]:
        unit_id = target_unit.id
        candidate_labels = {target_unit.nama.strip().lower()}
        if target_unit.ml_class_label:
            candidate_labels.add(target_unit.ml_class_label.strip().lower())

        aspirasi_count = int(
            (
                await session.execute(
                    select(func.count(Aspirasi.id)).where(
                        or_(
                            Aspirasi.unit_tujuan_id == unit_id,
                            and_(
                                Aspirasi.unit_tujuan_id.is_(None),
                                func.lower(Aspirasi.unit_tujuan).in_(candidate_labels),
                            ),
                        )
                    )
                )
            ).scalar_one()
            or 0
        )
        audiensi_count = int(
            (
                await session.execute(
                    select(func.count(Audiensi.id)).where(
                        or_(
                            Audiensi.unit_tujuan_id == unit_id,
                            and_(
                                Audiensi.unit_tujuan_id.is_(None),
                                func.lower(Audiensi.unit_tujuan).in_(candidate_labels),
                            ),
                        )
                    )
                )
            ).scalar_one()
            or 0
        )
        rekomendasi_count = int(
            (
                await session.execute(
                    select(func.count(RekomendasiIsu.id)).where(
                        or_(
                            RekomendasiIsu.unit_tujuan_id == unit_id,
                            and_(
                                RekomendasiIsu.unit_tujuan_id.is_(None),
                                func.lower(RekomendasiIsu.unit_tujuan).in_(candidate_labels),
                            ),
                        )
                    )
                )
            ).scalar_one()
            or 0
        )
        prediksi_conds = [PrediksiML.prediksi_unit_tujuan_id == unit_id]
        if target_unit.ml_class_label:
            prediksi_conds.append(
                and_(
                    PrediksiML.prediksi_unit_tujuan_id.is_(None),
                    func.lower(PrediksiML.prediksi_unit_tujuan)
                    == target_unit.ml_class_label.strip().lower(),
                )
            )
        prediksi_count = int(
            (
                await session.execute(
                    select(func.count(PrediksiML.id)).where(or_(*prediksi_conds))
                )
            ).scalar_one()
            or 0
        )
        validasi_count = int(
            (
                await session.execute(
                    select(func.count(RiwayatValidasiKlasifikasi.id)).where(
                        or_(
                            RiwayatValidasiKlasifikasi.awal_unit_tujuan_id == unit_id,
                            RiwayatValidasiKlasifikasi.final_unit_tujuan_id == unit_id,
                            and_(
                                RiwayatValidasiKlasifikasi.awal_unit_tujuan_id.is_(None),
                                func.lower(RiwayatValidasiKlasifikasi.awal_unit_tujuan).in_(
                                    candidate_labels
                                ),
                            ),
                            and_(
                                RiwayatValidasiKlasifikasi.final_unit_tujuan_id.is_(None),
                                func.lower(RiwayatValidasiKlasifikasi.final_unit_tujuan).in_(
                                    candidate_labels
                                ),
                            ),
                        )
                    )
                )
            ).scalar_one()
            or 0
        )
        return {
            "aspirasi": aspirasi_count,
            "audiensi": audiensi_count,
            "rekomendasi_isu": rekomendasi_count,
            "prediksi_ml": prediksi_count,
            "riwayat_validasi_klasifikasi": validasi_count,
        }
