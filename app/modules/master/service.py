from datetime import datetime, timezone
import math
from typing import Dict, Optional, Sequence

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    BadRequestException,
    ConflictException,
    NotFoundException,
    ValidationException,
)
from app.core.logging import get_logger
from app.core.response import PaginationMeta, build_pagination_meta
from app.modules.aspirations.models import Kategori
from app.modules.master.models import Fakultas, LokasiKejadian, ProgramStudi, UnitTujuan
from app.modules.master.repository import MasterDataRepository
from app.modules.master.schemas import (
    AdminCategoryDetailResponse,
    AdminCategoryListResponse,
    AdminCategoryMutationResponse,
    AdminCategoryResponse,
    AdminFacultyDetailResponse,
    AdminFacultyListResponse,
    AdminFacultyMutationResponse,
    AdminFacultyResponse,
    AdminLocationDetailResponse,
    AdminLocationListResponse,
    AdminLocationMutationResponse,
    AdminLocationResponse,
    AdminStudyProgramDetailResponse,
    AdminStudyProgramListResponse,
    AdminStudyProgramMutationResponse,
    AdminStudyProgramResponse,
    AdminTargetUnitDetailResponse,
    AdminTargetUnitListResponse,
    AdminTargetUnitMutationResponse,
    AdminTargetUnitResponse,
    CategoryCreateRequest,
    CategoryUpdateRequest,
    FacultyCreateRequest,
    FacultyUpdateRequest,
    LocationCreateRequest,
    LocationUpdateRequest,
    PublicFacultyListResponse,
    PublicFacultyResponse,
    PublicLocationListResponse,
    PublicLocationResponse,
    PublicStudyProgramListResponse,
    PublicStudyProgramResponse,
    InternalTargetUnitListResponse,
    InternalTargetUnitResponse,
    StudyProgramCreateRequest,
    StudyProgramUpdateRequest,
    TargetUnitCreateRequest,
    TargetUnitUpdateRequest,
)

logger = get_logger(__name__)

_ACTIVE_STATUS_VALUES = frozenset({"active", "aktif", "true", "1"})
_INACTIVE_STATUS_VALUES = frozenset({"inactive", "nonaktif", "false", "0"})
_VALID_SORT_ORDERS = frozenset({"asc", "desc"})


class MasterDataService:
    """Business logic for public metadata lookups and permission-guarded master CRUD."""

    # -----------------------------------------------------------------------
    # Shared Helpers
    # -----------------------------------------------------------------------

    @staticmethod
    def _parse_status_filter(raw_status: Optional[str]) -> Optional[bool]:
        if raw_status is None:
            return None
        cleaned = raw_status.strip().lower()
        if not cleaned or cleaned == "all":
            return None
        if cleaned in _ACTIVE_STATUS_VALUES:
            return True
        if cleaned in _INACTIVE_STATUS_VALUES:
            return False
        raise BadRequestException(
            message="Parameter filter status harus bernilai active, inactive, atau all.",
            code="INVALID_STATUS_FILTER",
        )

    @staticmethod
    def _parse_sort_params(
        *,
        sort_by: Optional[str],
        sort_order: Optional[str],
        allowed_fields: Sequence[str],
        default_field: str = "id",
    ) -> tuple[str, str]:
        resolved_field = (sort_by or default_field).strip().lower()
        if resolved_field not in allowed_fields:
            raise BadRequestException(
                message=(
                    f"Parameter sort_by '{resolved_field}' tidak valid. "
                    f"Pilihan yang diizinkan: {', '.join(allowed_fields)}."
                ),
                code="INVALID_SORT_FIELD",
            )
        resolved_order = (sort_order or "asc").strip().lower()
        if resolved_order not in _VALID_SORT_ORDERS:
            raise BadRequestException(
                message="Parameter sort_order harus bernilai asc atau desc.",
                code="INVALID_SORT_ORDER",
            )
        return resolved_field, resolved_order

    @staticmethod
    def _build_pagination_meta(page: int, limit: int, total_items: int) -> PaginationMeta:
        return build_pagination_meta(page, limit, total_items)

    @staticmethod
    def _serialize_faculty(row: Fakultas) -> AdminFacultyResponse:
        return AdminFacultyResponse.model_validate(row)

    @staticmethod
    def _serialize_study_program(row: ProgramStudi) -> AdminStudyProgramResponse:
        parent = row.fakultas
        return AdminStudyProgramResponse(
            id=row.id,
            fakultas_id=row.fakultas_id,
            fakultas_kode=parent.kode if parent is not None else None,
            fakultas_nama=parent.nama if parent is not None else None,
            kode=row.kode,
            nama=row.nama,
            jenjang=row.jenjang,
            is_active=row.is_active,
            created_at=row.created_at,
            updated_at=row.updated_at,
            deleted_at=row.deleted_at,
        )

    @staticmethod
    def _serialize_location(row: LokasiKejadian) -> AdminLocationResponse:
        return AdminLocationResponse.model_validate(row)

    @staticmethod
    def _serialize_category(row: Kategori) -> AdminCategoryResponse:
        return AdminCategoryResponse.model_validate(row)

    @staticmethod
    def _serialize_target_unit(row: UnitTujuan) -> AdminTargetUnitResponse:
        return AdminTargetUnitResponse(
            id=row.id,
            kode=row.kode,
            nama=row.nama,
            deskripsi=row.deskripsi,
            ml_class_label=row.ml_class_label,
            is_ml_canonical=row.ml_class_label is not None,
            is_active=row.is_active,
            created_at=row.created_at,
            updated_at=row.updated_at,
            deleted_at=row.deleted_at,
        )

    @staticmethod
    def _map_integrity_error(exc: IntegrityError) -> ConflictException:
        raw = str(getattr(exc, "orig", exc)).lower()
        if "uq_fakultas_nama" in raw:
            return ConflictException(
                message="Nama fakultas sudah terdaftar.",
                code="FACULTY_NAME_ALREADY_EXISTS",
            )
        if "uq_fakultas_kode" in raw:
            return ConflictException(
                message="Kode fakultas sudah terdaftar.",
                code="FACULTY_CODE_ALREADY_EXISTS",
            )
        if "uq_prodi_kode" in raw:
            return ConflictException(
                message="Kode program studi sudah terdaftar.",
                code="STUDY_PROGRAM_CODE_ALREADY_EXISTS",
            )
        if "uq_prodi_fakultas_nama_jenjang" in raw:
            return ConflictException(
                message="Program studi dengan fakultas, nama, dan jenjang tersebut sudah terdaftar.",
                code="STUDY_PROGRAM_ALREADY_EXISTS",
            )
        if "uq_lokasi_gedung_lantai" in raw:
            return ConflictException(
                message="Lokasi kejadian dengan kombinasi gedung dan lantai tersebut sudah terdaftar.",
                code="LOCATION_ALREADY_EXISTS",
            )
        if "uq_kategori_nama" in raw:
            return ConflictException(
                message="Nama kategori aspirasi sudah terdaftar.",
                code="CATEGORY_NAME_ALREADY_EXISTS",
            )
        if "uq_unit_tujuan_kode" in raw:
            return ConflictException(
                message="Kode unit tujuan sudah terdaftar dan tidak dapat digunakan ulang.",
                code="TARGET_UNIT_CODE_ALREADY_EXISTS",
            )
        if "uq_unit_tujuan_nama" in raw:
            return ConflictException(
                message="Nama unit tujuan sudah terdaftar.",
                code="TARGET_UNIT_NAME_ALREADY_EXISTS",
            )
        if "uq_unit_tujuan_ml_class" in raw:
            return ConflictException(
                message="Label kelas ML unit tujuan sudah terpetakan pada entitas lain.",
                code="TARGET_UNIT_ML_CLASS_CONFLICT",
            )
        return ConflictException(
            message="Terjadi konflik keunikan atau relasi data master.",
            code="DATABASE_CONFLICT",
        )

    @staticmethod
    def _ensure_not_referenced(
        references: Dict[str, int],
        *,
        entity_label: str,
    ) -> None:
        total = sum(references.values())
        if total > 0:
            raise ConflictException(
                message=(
                    f"{entity_label} masih direferensikan oleh data terkait dan tidak dapat dihapus. "
                    "Gunakan penonaktifan (is_active=false) melalui PATCH untuk menjaga integritas historis."
                ),
                code="MASTER_DATA_IN_USE",
                details={"references": references},
            )

    # -----------------------------------------------------------------------
    # 1. Public Read-Only Metadata Services (/api/v1/meta/*)
    # -----------------------------------------------------------------------

    @classmethod
    async def list_public_faculties(cls, session: AsyncSession) -> PublicFacultyListResponse:
        rows = await MasterDataRepository.list_public_faculties(session)
        return PublicFacultyListResponse(
            faculties=[PublicFacultyResponse.model_validate(row) for row in rows]
        )

    @classmethod
    async def list_public_study_programs(
        cls,
        session: AsyncSession,
        *,
        fakultas_id: Optional[int] = None,
    ) -> PublicStudyProgramListResponse:
        rows = await MasterDataRepository.list_public_study_programs(
            session,
            fakultas_id=fakultas_id,
        )
        return PublicStudyProgramListResponse(
            study_programs=[PublicStudyProgramResponse.model_validate(row) for row in rows]
        )

    @classmethod
    async def list_public_locations(cls, session: AsyncSession) -> PublicLocationListResponse:
        rows = await MasterDataRepository.list_public_locations(session)
        return PublicLocationListResponse(
            locations=[PublicLocationResponse.model_validate(row) for row in rows]
        )

    @classmethod
    async def list_internal_target_units(
        cls,
        session: AsyncSession,
    ) -> InternalTargetUnitListResponse:
        rows = await MasterDataRepository.list_active_target_units(session)
        return InternalTargetUnitListResponse(
            target_units=[InternalTargetUnitResponse.model_validate(row) for row in rows]
        )

    # -----------------------------------------------------------------------
    # 2. Fakultas CRUD (master.fakultas.manage)
    # -----------------------------------------------------------------------

    @classmethod
    async def list_faculties(
        cls,
        session: AsyncSession,
        *,
        page: int,
        limit: int,
        search: Optional[str],
        status: Optional[str],
        include_deleted: bool,
        sort_by: Optional[str],
        sort_order: Optional[str],
    ) -> AdminFacultyListResponse:
        parsed_status = cls._parse_status_filter(status)
        resolved_sort_by, resolved_sort_order = cls._parse_sort_params(
            sort_by=sort_by,
            sort_order=sort_order,
            allowed_fields=tuple(MasterDataRepository._FACULTY_SORT_MAP.keys()),
        )
        rows, total = await MasterDataRepository.list_faculties(
            session,
            page=page,
            limit=limit,
            search=search,
            is_active=parsed_status,
            include_deleted=include_deleted,
            sort_by=resolved_sort_by,
            sort_order=resolved_sort_order,
        )
        return AdminFacultyListResponse(
            data=[cls._serialize_faculty(row) for row in rows],
            meta=cls._build_pagination_meta(page, limit, total),
        )

    @classmethod
    async def get_faculty_detail(
        cls,
        session: AsyncSession,
        faculty_id: int,
        *,
        include_deleted: bool = False,
    ) -> AdminFacultyDetailResponse:
        row = await MasterDataRepository.get_faculty_by_id(
            session,
            faculty_id,
            include_deleted=include_deleted,
        )
        if row is None:
            raise NotFoundException(
                message="Data master fakultas tidak ditemukan.",
                code="FACULTY_NOT_FOUND",
            )
        refs = await MasterDataRepository.count_faculty_references(session, row.id)
        return AdminFacultyDetailResponse(
            item=cls._serialize_faculty(row),
            references=refs,
            is_referenced=sum(refs.values()) > 0,
        )

    @classmethod
    async def create_faculty(
        cls,
        session: AsyncSession,
        *,
        actor_id: int,
        payload: FacultyCreateRequest,
    ) -> AdminFacultyMutationResponse:
        if await MasterDataRepository.faculty_exists_by_nama(session, payload.nama):
            raise ConflictException(
                message="Nama fakultas sudah terdaftar.",
                code="FACULTY_NAME_ALREADY_EXISTS",
            )
        if payload.kode is not None and await MasterDataRepository.faculty_exists_by_kode(
            session,
            payload.kode,
        ):
            raise ConflictException(
                message="Kode fakultas sudah terdaftar.",
                code="FACULTY_CODE_ALREADY_EXISTS",
            )

        row = Fakultas(
            kode=payload.kode,
            nama=payload.nama,
            is_active=payload.is_active,
        )
        session.add(row)
        try:
            await session.commit()
            await session.refresh(row)
        except IntegrityError as exc:
            await session.rollback()
            raise cls._map_integrity_error(exc) from exc

        logger.info("Master fakultas created (id=%s, actor_id=%s)", row.id, actor_id)
        return AdminFacultyMutationResponse(
            item=cls._serialize_faculty(row),
            message="Data master fakultas berhasil ditambahkan.",
        )

    @classmethod
    async def update_faculty(
        cls,
        session: AsyncSession,
        *,
        actor_id: int,
        faculty_id: int,
        payload: FacultyUpdateRequest,
    ) -> AdminFacultyMutationResponse:
        row = await MasterDataRepository.get_faculty_by_id(
            session,
            faculty_id,
            include_deleted=False,
        )
        if row is None:
            raise NotFoundException(
                message="Data master fakultas tidak ditemukan.",
                code="FACULTY_NOT_FOUND",
            )

        fields = payload.model_fields_set
        if "nama" in fields and payload.nama is not None:
            if await MasterDataRepository.faculty_exists_by_nama(
                session,
                payload.nama,
                exclude_id=row.id,
            ):
                raise ConflictException(
                    message="Nama fakultas sudah terdaftar.",
                    code="FACULTY_NAME_ALREADY_EXISTS",
                )
            row.nama = payload.nama

        if "kode" in fields:
            if payload.kode is not None and await MasterDataRepository.faculty_exists_by_kode(
                session,
                payload.kode,
                exclude_id=row.id,
            ):
                raise ConflictException(
                    message="Kode fakultas sudah terdaftar.",
                    code="FACULTY_CODE_ALREADY_EXISTS",
                )
            row.kode = payload.kode

        if "is_active" in fields and payload.is_active is not None:
            row.is_active = payload.is_active

        try:
            await session.commit()
            await session.refresh(row)
        except IntegrityError as exc:
            await session.rollback()
            raise cls._map_integrity_error(exc) from exc

        logger.info(
            "Master fakultas updated (id=%s, is_active=%s, actor_id=%s)",
            row.id,
            row.is_active,
            actor_id,
        )
        return AdminFacultyMutationResponse(
            item=cls._serialize_faculty(row),
            message="Data master fakultas berhasil diperbarui.",
        )

    @classmethod
    async def delete_faculty(
        cls,
        session: AsyncSession,
        *,
        actor_id: int,
        faculty_id: int,
    ) -> AdminFacultyMutationResponse:
        row = await MasterDataRepository.get_faculty_by_id(
            session,
            faculty_id,
            include_deleted=False,
        )
        if row is None:
            raise NotFoundException(
                message="Data master fakultas tidak ditemukan.",
                code="FACULTY_NOT_FOUND",
            )

        refs = await MasterDataRepository.count_faculty_references(session, row.id)
        cls._ensure_not_referenced(refs, entity_label="Data master fakultas")

        row.is_active = False
        row.deleted_at = datetime.now(timezone.utc)
        await session.commit()
        await session.refresh(row)

        logger.info("Master fakultas soft-deleted (id=%s, actor_id=%s)", row.id, actor_id)
        return AdminFacultyMutationResponse(
            item=cls._serialize_faculty(row),
            message="Data master fakultas berhasil diarsipkan (soft delete).",
        )

    # -----------------------------------------------------------------------
    # 3. Program Studi CRUD (master.prodi.manage)
    # -----------------------------------------------------------------------

    @classmethod
    async def list_study_programs(
        cls,
        session: AsyncSession,
        *,
        page: int,
        limit: int,
        search: Optional[str],
        fakultas_id: Optional[int],
        jenjang: Optional[str],
        status: Optional[str],
        include_deleted: bool,
        sort_by: Optional[str],
        sort_order: Optional[str],
    ) -> AdminStudyProgramListResponse:
        parsed_status = cls._parse_status_filter(status)
        resolved_sort_by, resolved_sort_order = cls._parse_sort_params(
            sort_by=sort_by,
            sort_order=sort_order,
            allowed_fields=tuple(MasterDataRepository._STUDY_PROGRAM_SORT_MAP.keys()),
        )
        rows, total = await MasterDataRepository.list_study_programs(
            session,
            page=page,
            limit=limit,
            search=search,
            fakultas_id=fakultas_id,
            jenjang=jenjang,
            is_active=parsed_status,
            include_deleted=include_deleted,
            sort_by=resolved_sort_by,
            sort_order=resolved_sort_order,
        )
        return AdminStudyProgramListResponse(
            data=[cls._serialize_study_program(row) for row in rows],
            meta=cls._build_pagination_meta(page, limit, total),
        )

    @classmethod
    async def get_study_program_detail(
        cls,
        session: AsyncSession,
        study_program_id: int,
        *,
        include_deleted: bool = False,
    ) -> AdminStudyProgramDetailResponse:
        row = await MasterDataRepository.get_study_program_by_id(
            session,
            study_program_id,
            include_deleted=include_deleted,
        )
        if row is None:
            raise NotFoundException(
                message="Data master program studi tidak ditemukan.",
                code="STUDY_PROGRAM_NOT_FOUND",
            )
        refs = await MasterDataRepository.count_study_program_references(session, row.id)
        return AdminStudyProgramDetailResponse(
            item=cls._serialize_study_program(row),
            references=refs,
            is_referenced=sum(refs.values()) > 0,
        )

    @classmethod
    async def create_study_program(
        cls,
        session: AsyncSession,
        *,
        actor_id: int,
        payload: StudyProgramCreateRequest,
    ) -> AdminStudyProgramMutationResponse:
        fakultas = await MasterDataRepository.get_faculty_by_id(
            session,
            payload.fakultas_id,
            include_deleted=False,
        )
        if fakultas is None:
            raise NotFoundException(
                message="Fakultas induk tidak ditemukan.",
                code="FACULTY_NOT_FOUND",
            )
        if payload.is_active and not fakultas.is_active:
            raise ValidationException(
                message="Tidak dapat membuat program studi aktif pada fakultas yang nonaktif.",
                code="FACULTY_INACTIVE",
            )

        if payload.kode is not None and await MasterDataRepository.study_program_exists_by_kode(
            session,
            payload.kode,
        ):
            raise ConflictException(
                message="Kode program studi sudah terdaftar.",
                code="STUDY_PROGRAM_CODE_ALREADY_EXISTS",
            )
        if await MasterDataRepository.study_program_exists_by_identity(
            session,
            fakultas_id=payload.fakultas_id,
            nama=payload.nama,
            jenjang=payload.jenjang,
        ):
            raise ConflictException(
                message="Program studi dengan fakultas, nama, dan jenjang tersebut sudah terdaftar.",
                code="STUDY_PROGRAM_ALREADY_EXISTS",
            )

        row = ProgramStudi(
            fakultas_id=payload.fakultas_id,
            kode=payload.kode,
            nama=payload.nama,
            jenjang=payload.jenjang,
            is_active=payload.is_active,
        )
        session.add(row)
        try:
            await session.commit()
        except IntegrityError as exc:
            await session.rollback()
            raise cls._map_integrity_error(exc) from exc

        loaded = await MasterDataRepository.get_study_program_by_id(
            session,
            row.id,
            include_deleted=True,
        )
        assert loaded is not None
        logger.info(
            "Master program_studi created (id=%s, fakultas_id=%s, actor_id=%s)",
            loaded.id,
            loaded.fakultas_id,
            actor_id,
        )
        return AdminStudyProgramMutationResponse(
            item=cls._serialize_study_program(loaded),
            message="Data master program studi berhasil ditambahkan.",
        )

    @classmethod
    async def update_study_program(
        cls,
        session: AsyncSession,
        *,
        actor_id: int,
        study_program_id: int,
        payload: StudyProgramUpdateRequest,
    ) -> AdminStudyProgramMutationResponse:
        row = await MasterDataRepository.get_study_program_by_id(
            session,
            study_program_id,
            include_deleted=False,
        )
        if row is None:
            raise NotFoundException(
                message="Data master program studi tidak ditemukan.",
                code="STUDY_PROGRAM_NOT_FOUND",
            )

        fields = payload.model_fields_set
        target_fakultas_id = (
            payload.fakultas_id
            if ("fakultas_id" in fields and payload.fakultas_id is not None)
            else row.fakultas_id
        )
        target_nama = (
            payload.nama
            if ("nama" in fields and payload.nama is not None)
            else row.nama
        )
        target_jenjang = (
            payload.jenjang
            if ("jenjang" in fields and payload.jenjang is not None)
            else row.jenjang
        )
        target_is_active = (
            payload.is_active
            if ("is_active" in fields and payload.is_active is not None)
            else row.is_active
        )

        # Prevent cross-faculty reparenting if already referenced by aspirations or student profiles
        if target_fakultas_id != row.fakultas_id:
            refs = await MasterDataRepository.count_study_program_references(session, row.id)
            if sum(refs.values()) > 0:
                raise ConflictException(
                    message=(
                        "Fakultas induk program studi tidak dapat diubah karena program studi "
                        "sudah direferensikan oleh aspirasi atau profil mahasiswa."
                    ),
                    code="MASTER_DATA_IN_USE",
                    details={"references": refs},
                )

        parent_faculty = await MasterDataRepository.get_faculty_by_id(
            session,
            target_fakultas_id,
            include_deleted=False,
        )
        if parent_faculty is None:
            raise NotFoundException(
                message="Fakultas induk tidak ditemukan.",
                code="FACULTY_NOT_FOUND",
            )
        if target_is_active and not parent_faculty.is_active:
            raise ValidationException(
                message="Program studi tidak dapat diaktifkan karena fakultas induknya sedang nonaktif.",
                code="FACULTY_INACTIVE",
            )

        if "kode" in fields:
            if payload.kode is not None and await MasterDataRepository.study_program_exists_by_kode(
                session,
                payload.kode,
                exclude_id=row.id,
            ):
                raise ConflictException(
                    message="Kode program studi sudah terdaftar.",
                    code="STUDY_PROGRAM_CODE_ALREADY_EXISTS",
                )
            row.kode = payload.kode

        if await MasterDataRepository.study_program_exists_by_identity(
            session,
            fakultas_id=target_fakultas_id,
            nama=target_nama,
            jenjang=target_jenjang,
            exclude_id=row.id,
        ):
            raise ConflictException(
                message="Program studi dengan fakultas, nama, dan jenjang tersebut sudah terdaftar.",
                code="STUDY_PROGRAM_ALREADY_EXISTS",
            )

        row.fakultas_id = target_fakultas_id
        row.nama = target_nama
        row.jenjang = target_jenjang
        row.is_active = target_is_active

        try:
            await session.commit()
        except IntegrityError as exc:
            await session.rollback()
            raise cls._map_integrity_error(exc) from exc

        loaded = await MasterDataRepository.get_study_program_by_id(
            session,
            row.id,
            include_deleted=True,
        )
        assert loaded is not None
        logger.info(
            "Master program_studi updated (id=%s, is_active=%s, actor_id=%s)",
            loaded.id,
            loaded.is_active,
            actor_id,
        )
        return AdminStudyProgramMutationResponse(
            item=cls._serialize_study_program(loaded),
            message="Data master program studi berhasil diperbarui.",
        )

    @classmethod
    async def delete_study_program(
        cls,
        session: AsyncSession,
        *,
        actor_id: int,
        study_program_id: int,
    ) -> AdminStudyProgramMutationResponse:
        row = await MasterDataRepository.get_study_program_by_id(
            session,
            study_program_id,
            include_deleted=False,
        )
        if row is None:
            raise NotFoundException(
                message="Data master program studi tidak ditemukan.",
                code="STUDY_PROGRAM_NOT_FOUND",
            )

        refs = await MasterDataRepository.count_study_program_references(session, row.id)
        cls._ensure_not_referenced(refs, entity_label="Data master program studi")

        row.is_active = False
        row.deleted_at = datetime.now(timezone.utc)
        await session.commit()

        loaded = await MasterDataRepository.get_study_program_by_id(
            session,
            row.id,
            include_deleted=True,
        )
        assert loaded is not None
        logger.info("Master program_studi soft-deleted (id=%s, actor_id=%s)", loaded.id, actor_id)
        return AdminStudyProgramMutationResponse(
            item=cls._serialize_study_program(loaded),
            message="Data master program studi berhasil diarsipkan (soft delete).",
        )

    # -----------------------------------------------------------------------
    # 4. Lokasi Kejadian CRUD (master.lokasi.manage)
    # -----------------------------------------------------------------------

    @classmethod
    async def list_locations(
        cls,
        session: AsyncSession,
        *,
        page: int,
        limit: int,
        search: Optional[str],
        status: Optional[str],
        include_deleted: bool,
        sort_by: Optional[str],
        sort_order: Optional[str],
    ) -> AdminLocationListResponse:
        parsed_status = cls._parse_status_filter(status)
        resolved_sort_by, resolved_sort_order = cls._parse_sort_params(
            sort_by=sort_by,
            sort_order=sort_order,
            allowed_fields=tuple(MasterDataRepository._LOCATION_SORT_MAP.keys()),
        )
        rows, total = await MasterDataRepository.list_locations(
            session,
            page=page,
            limit=limit,
            search=search,
            is_active=parsed_status,
            include_deleted=include_deleted,
            sort_by=resolved_sort_by,
            sort_order=resolved_sort_order,
        )
        return AdminLocationListResponse(
            data=[cls._serialize_location(row) for row in rows],
            meta=cls._build_pagination_meta(page, limit, total),
        )

    @classmethod
    async def get_location_detail(
        cls,
        session: AsyncSession,
        location_id: int,
        *,
        include_deleted: bool = False,
    ) -> AdminLocationDetailResponse:
        row = await MasterDataRepository.get_location_by_id(
            session,
            location_id,
            include_deleted=include_deleted,
        )
        if row is None:
            raise NotFoundException(
                message="Data master lokasi kejadian tidak ditemukan.",
                code="LOCATION_NOT_FOUND",
            )
        refs = await MasterDataRepository.count_location_references(session, row.id)
        return AdminLocationDetailResponse(
            item=cls._serialize_location(row),
            references=refs,
            is_referenced=sum(refs.values()) > 0,
        )

    @classmethod
    async def create_location(
        cls,
        session: AsyncSession,
        *,
        actor_id: int,
        payload: LocationCreateRequest,
    ) -> AdminLocationMutationResponse:
        if await MasterDataRepository.location_exists_by_building_floor(
            session,
            nama_gedung=payload.nama_gedung,
            lantai=payload.lantai,
        ):
            raise ConflictException(
                message="Lokasi kejadian dengan kombinasi gedung dan lantai tersebut sudah terdaftar.",
                code="LOCATION_ALREADY_EXISTS",
            )

        row = LokasiKejadian(
            nama_gedung=payload.nama_gedung,
            lantai=payload.lantai,
            keterangan=payload.keterangan,
            is_active=payload.is_active,
        )
        session.add(row)
        try:
            await session.commit()
            await session.refresh(row)
        except IntegrityError as exc:
            await session.rollback()
            raise cls._map_integrity_error(exc) from exc

        logger.info("Master lokasi_kejadian created (id=%s, actor_id=%s)", row.id, actor_id)
        return AdminLocationMutationResponse(
            item=cls._serialize_location(row),
            message="Data master lokasi kejadian berhasil ditambahkan.",
        )

    @classmethod
    async def update_location(
        cls,
        session: AsyncSession,
        *,
        actor_id: int,
        location_id: int,
        payload: LocationUpdateRequest,
    ) -> AdminLocationMutationResponse:
        row = await MasterDataRepository.get_location_by_id(
            session,
            location_id,
            include_deleted=False,
        )
        if row is None:
            raise NotFoundException(
                message="Data master lokasi kejadian tidak ditemukan.",
                code="LOCATION_NOT_FOUND",
            )

        fields = payload.model_fields_set
        target_gedung = (
            payload.nama_gedung
            if ("nama_gedung" in fields and payload.nama_gedung is not None)
            else row.nama_gedung
        )
        target_lantai = (
            payload.lantai
            if ("lantai" in fields and payload.lantai is not None)
            else row.lantai
        )

        if await MasterDataRepository.location_exists_by_building_floor(
            session,
            nama_gedung=target_gedung,
            lantai=target_lantai,
            exclude_id=row.id,
        ):
            raise ConflictException(
                message="Lokasi kejadian dengan kombinasi gedung dan lantai tersebut sudah terdaftar.",
                code="LOCATION_ALREADY_EXISTS",
            )

        row.nama_gedung = target_gedung
        row.lantai = target_lantai
        if "keterangan" in fields:
            row.keterangan = payload.keterangan
        if "is_active" in fields and payload.is_active is not None:
            row.is_active = payload.is_active

        try:
            await session.commit()
            await session.refresh(row)
        except IntegrityError as exc:
            await session.rollback()
            raise cls._map_integrity_error(exc) from exc

        logger.info(
            "Master lokasi_kejadian updated (id=%s, is_active=%s, actor_id=%s)",
            row.id,
            row.is_active,
            actor_id,
        )
        return AdminLocationMutationResponse(
            item=cls._serialize_location(row),
            message="Data master lokasi kejadian berhasil diperbarui.",
        )

    @classmethod
    async def delete_location(
        cls,
        session: AsyncSession,
        *,
        actor_id: int,
        location_id: int,
    ) -> AdminLocationMutationResponse:
        row = await MasterDataRepository.get_location_by_id(
            session,
            location_id,
            include_deleted=False,
        )
        if row is None:
            raise NotFoundException(
                message="Data master lokasi kejadian tidak ditemukan.",
                code="LOCATION_NOT_FOUND",
            )

        refs = await MasterDataRepository.count_location_references(session, row.id)
        cls._ensure_not_referenced(refs, entity_label="Data master lokasi kejadian")

        row.is_active = False
        row.deleted_at = datetime.now(timezone.utc)
        await session.commit()
        await session.refresh(row)

        logger.info("Master lokasi_kejadian soft-deleted (id=%s, actor_id=%s)", row.id, actor_id)
        return AdminLocationMutationResponse(
            item=cls._serialize_location(row),
            message="Data master lokasi kejadian berhasil diarsipkan (soft delete).",
        )

    # -----------------------------------------------------------------------
    # 5. Kategori Aspirasi CRUD (master.kategori.manage)
    # -----------------------------------------------------------------------

    @classmethod
    async def list_categories(
        cls,
        session: AsyncSession,
        *,
        page: int,
        limit: int,
        search: Optional[str],
        status: Optional[str],
        include_deleted: bool,
        sort_by: Optional[str],
        sort_order: Optional[str],
    ) -> AdminCategoryListResponse:
        parsed_status = cls._parse_status_filter(status)
        resolved_sort_by, resolved_sort_order = cls._parse_sort_params(
            sort_by=sort_by,
            sort_order=sort_order,
            allowed_fields=tuple(MasterDataRepository._CATEGORY_SORT_MAP.keys()),
        )
        rows, total = await MasterDataRepository.list_categories(
            session,
            page=page,
            limit=limit,
            search=search,
            is_active=parsed_status,
            include_deleted=include_deleted,
            sort_by=resolved_sort_by,
            sort_order=resolved_sort_order,
        )
        return AdminCategoryListResponse(
            data=[cls._serialize_category(row) for row in rows],
            meta=cls._build_pagination_meta(page, limit, total),
        )

    @classmethod
    async def get_category_detail(
        cls,
        session: AsyncSession,
        category_id: int,
        *,
        include_deleted: bool = False,
    ) -> AdminCategoryDetailResponse:
        row = await MasterDataRepository.get_category_by_id(
            session,
            category_id,
            include_deleted=include_deleted,
        )
        if row is None:
            raise NotFoundException(
                message="Data master kategori aspirasi tidak ditemukan.",
                code="CATEGORY_NOT_FOUND",
            )
        refs = await MasterDataRepository.count_category_references(session, row.id)
        return AdminCategoryDetailResponse(
            item=cls._serialize_category(row),
            references=refs,
            is_referenced=sum(refs.values()) > 0,
        )

    @classmethod
    async def create_category(
        cls,
        session: AsyncSession,
        *,
        actor_id: int,
        payload: CategoryCreateRequest,
    ) -> AdminCategoryMutationResponse:
        if await MasterDataRepository.category_exists_by_nama(session, payload.nama):
            raise ConflictException(
                message="Nama kategori aspirasi sudah terdaftar.",
                code="CATEGORY_NAME_ALREADY_EXISTS",
            )

        row = Kategori(
            nama=payload.nama,
            deskripsi=payload.deskripsi,
            target_sla_hari=payload.target_sla_hari,
            is_active=payload.is_active,
        )
        session.add(row)
        try:
            await session.commit()
            await session.refresh(row)
        except IntegrityError as exc:
            await session.rollback()
            raise cls._map_integrity_error(exc) from exc

        logger.info("Master kategori created (id=%s, actor_id=%s)", row.id, actor_id)
        return AdminCategoryMutationResponse(
            item=cls._serialize_category(row),
            message="Data master kategori aspirasi berhasil ditambahkan.",
        )

    @classmethod
    async def update_category(
        cls,
        session: AsyncSession,
        *,
        actor_id: int,
        category_id: int,
        payload: CategoryUpdateRequest,
    ) -> AdminCategoryMutationResponse:
        row = await MasterDataRepository.get_category_by_id(
            session,
            category_id,
            include_deleted=False,
        )
        if row is None:
            raise NotFoundException(
                message="Data master kategori aspirasi tidak ditemukan.",
                code="CATEGORY_NOT_FOUND",
            )

        fields = payload.model_fields_set
        if "nama" in fields and payload.nama is not None:
            if await MasterDataRepository.category_exists_by_nama(
                session,
                payload.nama,
                exclude_id=row.id,
            ):
                raise ConflictException(
                    message="Nama kategori aspirasi sudah terdaftar.",
                    code="CATEGORY_NAME_ALREADY_EXISTS",
                )
            row.nama = payload.nama

        if "deskripsi" in fields:
            row.deskripsi = payload.deskripsi
        if "target_sla_hari" in fields and payload.target_sla_hari is not None:
            row.target_sla_hari = payload.target_sla_hari
        if "is_active" in fields and payload.is_active is not None:
            row.is_active = payload.is_active

        try:
            await session.commit()
            await session.refresh(row)
        except IntegrityError as exc:
            await session.rollback()
            raise cls._map_integrity_error(exc) from exc

        logger.info(
            "Master kategori updated (id=%s, is_active=%s, actor_id=%s)",
            row.id,
            row.is_active,
            actor_id,
        )
        return AdminCategoryMutationResponse(
            item=cls._serialize_category(row),
            message="Data master kategori aspirasi berhasil diperbarui.",
        )

    @classmethod
    async def delete_category(
        cls,
        session: AsyncSession,
        *,
        actor_id: int,
        category_id: int,
    ) -> AdminCategoryMutationResponse:
        row = await MasterDataRepository.get_category_by_id(
            session,
            category_id,
            include_deleted=False,
        )
        if row is None:
            raise NotFoundException(
                message="Data master kategori aspirasi tidak ditemukan.",
                code="CATEGORY_NOT_FOUND",
            )

        refs = await MasterDataRepository.count_category_references(session, row.id)
        cls._ensure_not_referenced(refs, entity_label="Data master kategori aspirasi")

        row.is_active = False
        row.deleted_at = datetime.now(timezone.utc)
        await session.commit()
        await session.refresh(row)

        logger.info("Master kategori soft-deleted (id=%s, actor_id=%s)", row.id, actor_id)
        return AdminCategoryMutationResponse(
            item=cls._serialize_category(row),
            message="Data master kategori aspirasi berhasil diarsipkan (soft delete).",
        )

    # -----------------------------------------------------------------------
    # 6. Unit Tujuan CRUD (master.unit_tujuan.manage)
    # -----------------------------------------------------------------------

    @classmethod
    async def list_target_units(
        cls,
        session: AsyncSession,
        *,
        page: int,
        limit: int,
        search: Optional[str],
        status: Optional[str],
        include_deleted: bool,
        sort_by: Optional[str],
        sort_order: Optional[str],
    ) -> AdminTargetUnitListResponse:
        parsed_status = cls._parse_status_filter(status)
        resolved_sort_by, resolved_sort_order = cls._parse_sort_params(
            sort_by=sort_by,
            sort_order=sort_order,
            allowed_fields=tuple(MasterDataRepository._TARGET_UNIT_SORT_MAP.keys()),
        )
        rows, total = await MasterDataRepository.list_target_units(
            session,
            page=page,
            limit=limit,
            search=search,
            is_active=parsed_status,
            include_deleted=include_deleted,
            sort_by=resolved_sort_by,
            sort_order=resolved_sort_order,
        )
        return AdminTargetUnitListResponse(
            data=[cls._serialize_target_unit(row) for row in rows],
            meta=cls._build_pagination_meta(page, limit, total),
        )

    @classmethod
    async def get_target_unit_detail(
        cls,
        session: AsyncSession,
        target_unit_id: int,
        *,
        include_deleted: bool = False,
    ) -> AdminTargetUnitDetailResponse:
        row = await MasterDataRepository.get_target_unit_by_id(
            session,
            target_unit_id,
            include_deleted=include_deleted,
        )
        if row is None:
            raise NotFoundException(
                message="Data master unit tujuan tidak ditemukan.",
                code="TARGET_UNIT_NOT_FOUND",
            )
        refs = await MasterDataRepository.count_target_unit_references(session, row)
        return AdminTargetUnitDetailResponse(
            item=cls._serialize_target_unit(row),
            references=refs,
            is_referenced=sum(refs.values()) > 0,
        )

    @classmethod
    async def create_target_unit(
        cls,
        session: AsyncSession,
        *,
        actor_id: int,
        payload: TargetUnitCreateRequest,
    ) -> AdminTargetUnitMutationResponse:
        if await MasterDataRepository.target_unit_exists_by_kode(session, payload.kode):
            raise ConflictException(
                message="Kode unit tujuan sudah terdaftar dan tidak dapat digunakan ulang.",
                code="TARGET_UNIT_CODE_ALREADY_EXISTS",
            )
        if await MasterDataRepository.target_unit_exists_by_nama(session, payload.nama):
            raise ConflictException(
                message="Nama unit tujuan sudah terdaftar.",
                code="TARGET_UNIT_NAME_ALREADY_EXISTS",
            )

        # Explicitly keep ml_class_label=None so admin additions never alter ML classes.
        row = UnitTujuan(
            kode=payload.kode,
            nama=payload.nama,
            deskripsi=payload.deskripsi,
            ml_class_label=None,
            is_active=payload.is_active,
        )
        session.add(row)
        try:
            await session.commit()
            await session.refresh(row)
        except IntegrityError as exc:
            await session.rollback()
            raise cls._map_integrity_error(exc) from exc

        logger.info(
            "Master unit_tujuan created (id=%s, kode=%s, actor_id=%s)",
            row.id,
            row.kode,
            actor_id,
        )
        return AdminTargetUnitMutationResponse(
            item=cls._serialize_target_unit(row),
            message="Data master unit tujuan berhasil ditambahkan.",
        )

    @classmethod
    async def update_target_unit(
        cls,
        session: AsyncSession,
        *,
        actor_id: int,
        target_unit_id: int,
        payload: TargetUnitUpdateRequest,
    ) -> AdminTargetUnitMutationResponse:
        row = await MasterDataRepository.get_target_unit_by_id(
            session,
            target_unit_id,
            include_deleted=False,
        )
        if row is None:
            raise NotFoundException(
                message="Data master unit tujuan tidak ditemukan.",
                code="TARGET_UNIT_NOT_FOUND",
            )

        fields = payload.model_fields_set
        if "kode" in fields and payload.kode is not None and payload.kode != row.kode:
            refs = await MasterDataRepository.count_target_unit_references(session, row)
            if row.ml_class_label is not None or sum(refs.values()) > 0:
                raise ConflictException(
                    message=(
                        "Kode identitas unit tujuan terkunci dan tidak dapat diubah karena terikat "
                        "kelas model ML atau sudah direferensikan data operasional."
                    ),
                    code="TARGET_UNIT_CODE_LOCKED",
                )
            if await MasterDataRepository.target_unit_exists_by_kode(
                session,
                payload.kode,
                exclude_id=row.id,
            ):
                raise ConflictException(
                    message="Kode unit tujuan sudah terdaftar dan tidak dapat digunakan ulang.",
                    code="TARGET_UNIT_CODE_ALREADY_EXISTS",
                )
            row.kode = payload.kode

        if "nama" in fields and payload.nama is not None and payload.nama != row.nama:
            if await MasterDataRepository.target_unit_exists_by_nama(
                session,
                payload.nama,
                exclude_id=row.id,
            ):
                raise ConflictException(
                    message="Nama unit tujuan sudah terdaftar.",
                    code="TARGET_UNIT_NAME_ALREADY_EXISTS",
                )
            # Only updates master display name; ml_class_label and historical snapshots remain intact.
            row.nama = payload.nama

        if "deskripsi" in fields:
            row.deskripsi = payload.deskripsi
        if "is_active" in fields and payload.is_active is not None:
            row.is_active = payload.is_active

        try:
            await session.commit()
            await session.refresh(row)
        except IntegrityError as exc:
            await session.rollback()
            raise cls._map_integrity_error(exc) from exc

        logger.info(
            "Master unit_tujuan updated (id=%s, kode=%s, is_active=%s, is_ml_canonical=%s, actor_id=%s)",
            row.id,
            row.kode,
            row.is_active,
            row.ml_class_label is not None,
            actor_id,
        )
        return AdminTargetUnitMutationResponse(
            item=cls._serialize_target_unit(row),
            message="Data master unit tujuan berhasil diperbarui.",
        )

    @classmethod
    async def delete_target_unit(
        cls,
        session: AsyncSession,
        *,
        actor_id: int,
        target_unit_id: int,
    ) -> AdminTargetUnitMutationResponse:
        row = await MasterDataRepository.get_target_unit_by_id(
            session,
            target_unit_id,
            include_deleted=False,
        )
        if row is None:
            raise NotFoundException(
                message="Data master unit tujuan tidak ditemukan.",
                code="TARGET_UNIT_NOT_FOUND",
            )

        refs = await MasterDataRepository.count_target_unit_references(session, row)
        cls._ensure_not_referenced(refs, entity_label="Data master unit tujuan")

        row.is_active = False
        row.deleted_at = datetime.now(timezone.utc)
        await session.commit()
        await session.refresh(row)

        logger.info(
            "Master unit_tujuan soft-deleted (id=%s, kode=%s, actor_id=%s)",
            row.id,
            row.kode,
            actor_id,
        )
        return AdminTargetUnitMutationResponse(
            item=cls._serialize_target_unit(row),
            message="Data master unit tujuan berhasil diarsipkan (soft delete).",
        )
