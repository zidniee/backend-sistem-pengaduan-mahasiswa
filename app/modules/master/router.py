from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Path, Query, status

from app.core.response import ApiErrorResponse
from app.models.dependencies import DatabaseSession
from app.modules.auth.cookies import require_csrf
from app.modules.master.schemas import (
    AdminCategoryDetailResponse,
    AdminCategoryListResponse,
    AdminCategoryMutationResponse,
    AdminFacultyDetailResponse,
    AdminFacultyListResponse,
    AdminFacultyMutationResponse,
    AdminLocationDetailResponse,
    AdminLocationListResponse,
    AdminLocationMutationResponse,
    AdminStudyProgramDetailResponse,
    AdminStudyProgramListResponse,
    AdminStudyProgramMutationResponse,
    AdminTargetUnitDetailResponse,
    AdminTargetUnitListResponse,
    AdminTargetUnitMutationResponse,
    CategoryCreateRequest,
    CategoryUpdateRequest,
    FacultyCreateRequest,
    FacultyUpdateRequest,
    InternalTargetUnitListResponse,
    LocationCreateRequest,
    LocationUpdateRequest,
    PublicFacultyListResponse,
    PublicLocationListResponse,
    PublicStudyProgramListResponse,
    StudyProgramCreateRequest,
    StudyProgramUpdateRequest,
    TargetUnitCreateRequest,
    TargetUnitUpdateRequest,
)
from app.modules.master.service import MasterDataService
from app.modules.rbac import (
    AuthorizationContext,
    PermissionCode,
    require_any_permission,
    require_permissions,
)

public_meta_router = APIRouter(prefix="/meta", tags=["Metadata"])
internal_meta_router = APIRouter(prefix="/dashboard/meta", tags=["Internal Metadata"])
admin_master_router = APIRouter(prefix="/admin/meta", tags=["Master Data Management"])
router = APIRouter()

ReadTargetUnitsAuth = Annotated[
    AuthorizationContext,
    Depends(
        require_any_permission(
            PermissionCode.ASPIRATION_VIEW,
            PermissionCode.ASPIRATION_ASSIGN,
            PermissionCode.CLASSIFICATION_VALIDATE,
            PermissionCode.DASHBOARD_VIEW,
            PermissionCode.ADVOCACY_MANAGE,
            PermissionCode.REPORT_EXPORT,
            PermissionCode.MASTER_UNIT_TUJUAN_MANAGE,
        )
    ),
]

ManageFacultyAuth = Annotated[
    AuthorizationContext,
    Depends(require_permissions(PermissionCode.MASTER_FAKULTAS_MANAGE)),
]
ManageStudyProgramAuth = Annotated[
    AuthorizationContext,
    Depends(require_permissions(PermissionCode.MASTER_PRODI_MANAGE)),
]
ManageLocationAuth = Annotated[
    AuthorizationContext,
    Depends(require_permissions(PermissionCode.MASTER_LOKASI_MANAGE)),
]
ManageCategoryAuth = Annotated[
    AuthorizationContext,
    Depends(require_permissions(PermissionCode.MASTER_KATEGORI_MANAGE)),
]
ManageTargetUnitAuth = Annotated[
    AuthorizationContext,
    Depends(require_permissions(PermissionCode.MASTER_UNIT_TUJUAN_MANAGE)),
]
CsrfProtection = Annotated[None, Depends(require_csrf)]

_PUBLIC_META_ERROR_RESPONSES = {
    status.HTTP_429_TOO_MANY_REQUESTS: {"model": ApiErrorResponse},
    status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ApiErrorResponse},
    status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ApiErrorResponse},
}

_ADMIN_ERROR_RESPONSES = {
    status.HTTP_400_BAD_REQUEST: {"model": ApiErrorResponse},
    status.HTTP_401_UNAUTHORIZED: {"model": ApiErrorResponse},
    status.HTTP_403_FORBIDDEN: {"model": ApiErrorResponse},
    status.HTTP_404_NOT_FOUND: {"model": ApiErrorResponse},
    status.HTTP_409_CONFLICT: {"model": ApiErrorResponse},
    status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ApiErrorResponse},
    status.HTTP_429_TOO_MANY_REQUESTS: {"model": ApiErrorResponse},
    status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ApiErrorResponse},
    status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ApiErrorResponse},
}


# ===========================================================================
# 1. Public Read-Only Metadata Endpoints (/api/v1/meta/*)
# ===========================================================================


@public_meta_router.get(
    "/faculties",
    response_model=PublicFacultyListResponse,
    status_code=status.HTTP_200_OK,
    summary="Ambil daftar fakultas aktif",
    responses=_PUBLIC_META_ERROR_RESPONSES,
)
async def list_public_faculties(db: DatabaseSession) -> PublicFacultyListResponse:
    """Return active, non-deleted faculties for public form dropdowns."""
    return await MasterDataService.list_public_faculties(db)


@public_meta_router.get(
    "/study-programs",
    response_model=PublicStudyProgramListResponse,
    status_code=status.HTTP_200_OK,
    summary="Ambil daftar program studi aktif (opsional filter fakultas)",
    responses=_PUBLIC_META_ERROR_RESPONSES,
)
async def list_public_study_programs(
    db: DatabaseSession,
    fakultas_id: Optional[int] = Query(
        None,
        ge=1,
        description="Filter program studi berdasarkan ID fakultas induk aktif",
    ),
) -> PublicStudyProgramListResponse:
    """Return active study programs belonging to active faculties."""
    return await MasterDataService.list_public_study_programs(db, fakultas_id=fakultas_id)


@public_meta_router.get(
    "/locations",
    response_model=PublicLocationListResponse,
    status_code=status.HTTP_200_OK,
    summary="Ambil daftar lokasi kejadian aktif",
    responses=_PUBLIC_META_ERROR_RESPONSES,
)
async def list_public_locations(db: DatabaseSession) -> PublicLocationListResponse:
    """Return active, non-deleted incident locations for public form selection."""
    return await MasterDataService.list_public_locations(db)


# ===========================================================================
# 1b. Internal Authenticated Metadata Endpoints (/api/v1/dashboard/meta/*)
# ===========================================================================


@internal_meta_router.get(
    "/target-units",
    response_model=InternalTargetUnitListResponse,
    status_code=status.HTTP_200_OK,
    summary="Ambil daftar unit tujuan aktif untuk operasional internal",
    description=(
        "Mengambil daftar master unit tujuan aktif (`is_active=True`, `deleted_at IS NULL`) "
        "khusus untuk proses internal terautentikasi (validasi HITL, workflow, advokasi, laporan, "
        "dashboard, dan pengelolaan master)."
    ),
    responses=_ADMIN_ERROR_RESPONSES,
)
async def list_internal_target_units(
    _actor_ctx: ReadTargetUnitsAuth,
    db: DatabaseSession,
) -> InternalTargetUnitListResponse:
    """Return active non-deleted target units strictly for authorized internal actors."""
    return await MasterDataService.list_internal_target_units(db)


# ===========================================================================
# 2. Admin Master Data — Fakultas (/api/v1/admin/meta/faculties)
# ===========================================================================


@admin_master_router.get(
    "/faculties",
    response_model=AdminFacultyListResponse,
    status_code=status.HTTP_200_OK,
    summary="Daftar master fakultas terpaginasi (master.fakultas.manage)",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_list_faculties(
    _actor_ctx: ManageFacultyAuth,
    db: DatabaseSession,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
    search: Optional[str] = Query(None, max_length=150),
    status_filter: Optional[str] = Query(None, alias="status", max_length=20),
    include_deleted: bool = Query(False),
    sort_by: str = Query("id", max_length=40),
    sort_order: str = Query("asc", max_length=10),
) -> AdminFacultyListResponse:
    return await MasterDataService.list_faculties(
        db,
        page=page,
        limit=limit,
        search=search,
        status=status_filter,
        include_deleted=include_deleted,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@admin_master_router.get(
    "/faculties/{faculty_id}",
    response_model=AdminFacultyDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Detail master fakultas beserta ringkasan referensi",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_get_faculty_detail(
    _actor_ctx: ManageFacultyAuth,
    db: DatabaseSession,
    faculty_id: int = Path(..., ge=1),
    include_deleted: bool = Query(False),
) -> AdminFacultyDetailResponse:
    return await MasterDataService.get_faculty_detail(
        db,
        faculty_id,
        include_deleted=include_deleted,
    )


@admin_master_router.post(
    "/faculties",
    response_model=AdminFacultyMutationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Tambah data master fakultas baru",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_create_faculty(
    actor_ctx: ManageFacultyAuth,
    _csrf: CsrfProtection,
    payload: FacultyCreateRequest,
    db: DatabaseSession,
) -> AdminFacultyMutationResponse:
    return await MasterDataService.create_faculty(
        db,
        actor_id=actor_ctx.user.id,
        payload=payload,
    )


@admin_master_router.patch(
    "/faculties/{faculty_id}",
    response_model=AdminFacultyMutationResponse,
    status_code=status.HTTP_200_OK,
    summary="Perbarui atau nonaktifkan/aktifkan data master fakultas",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_update_faculty(
    actor_ctx: ManageFacultyAuth,
    _csrf: CsrfProtection,
    payload: FacultyUpdateRequest,
    db: DatabaseSession,
    faculty_id: int = Path(..., ge=1),
) -> AdminFacultyMutationResponse:
    return await MasterDataService.update_faculty(
        db,
        actor_id=actor_ctx.user.id,
        faculty_id=faculty_id,
        payload=payload,
    )


@admin_master_router.delete(
    "/faculties/{faculty_id}",
    response_model=AdminFacultyMutationResponse,
    status_code=status.HTTP_200_OK,
    summary="Arsipkan (soft delete) data master fakultas yang belum direferensikan",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_delete_faculty(
    actor_ctx: ManageFacultyAuth,
    _csrf: CsrfProtection,
    db: DatabaseSession,
    faculty_id: int = Path(..., ge=1),
) -> AdminFacultyMutationResponse:
    return await MasterDataService.delete_faculty(
        db,
        actor_id=actor_ctx.user.id,
        faculty_id=faculty_id,
    )


# ===========================================================================
# 3. Admin Master Data — Program Studi (/api/v1/admin/meta/study-programs)
# ===========================================================================


@admin_master_router.get(
    "/study-programs",
    response_model=AdminStudyProgramListResponse,
    status_code=status.HTTP_200_OK,
    summary="Daftar master program studi terpaginasi (master.prodi.manage)",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_list_study_programs(
    _actor_ctx: ManageStudyProgramAuth,
    db: DatabaseSession,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
    search: Optional[str] = Query(None, max_length=150),
    fakultas_id: Optional[int] = Query(None, ge=1),
    jenjang: Optional[str] = Query(None, max_length=20),
    status_filter: Optional[str] = Query(None, alias="status", max_length=20),
    include_deleted: bool = Query(False),
    sort_by: str = Query("id", max_length=40),
    sort_order: str = Query("asc", max_length=10),
) -> AdminStudyProgramListResponse:
    return await MasterDataService.list_study_programs(
        db,
        page=page,
        limit=limit,
        search=search,
        fakultas_id=fakultas_id,
        jenjang=jenjang,
        status=status_filter,
        include_deleted=include_deleted,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@admin_master_router.get(
    "/study-programs/{study_program_id}",
    response_model=AdminStudyProgramDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Detail master program studi beserta ringkasan referensi",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_get_study_program_detail(
    _actor_ctx: ManageStudyProgramAuth,
    db: DatabaseSession,
    study_program_id: int = Path(..., ge=1),
    include_deleted: bool = Query(False),
) -> AdminStudyProgramDetailResponse:
    return await MasterDataService.get_study_program_detail(
        db,
        study_program_id,
        include_deleted=include_deleted,
    )


@admin_master_router.post(
    "/study-programs",
    response_model=AdminStudyProgramMutationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Tambah data master program studi baru",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_create_study_program(
    actor_ctx: ManageStudyProgramAuth,
    _csrf: CsrfProtection,
    payload: StudyProgramCreateRequest,
    db: DatabaseSession,
) -> AdminStudyProgramMutationResponse:
    return await MasterDataService.create_study_program(
        db,
        actor_id=actor_ctx.user.id,
        payload=payload,
    )


@admin_master_router.patch(
    "/study-programs/{study_program_id}",
    response_model=AdminStudyProgramMutationResponse,
    status_code=status.HTTP_200_OK,
    summary="Perbarui atau nonaktifkan/aktifkan data master program studi",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_update_study_program(
    actor_ctx: ManageStudyProgramAuth,
    _csrf: CsrfProtection,
    payload: StudyProgramUpdateRequest,
    db: DatabaseSession,
    study_program_id: int = Path(..., ge=1),
) -> AdminStudyProgramMutationResponse:
    return await MasterDataService.update_study_program(
        db,
        actor_id=actor_ctx.user.id,
        study_program_id=study_program_id,
        payload=payload,
    )


@admin_master_router.delete(
    "/study-programs/{study_program_id}",
    response_model=AdminStudyProgramMutationResponse,
    status_code=status.HTTP_200_OK,
    summary="Arsipkan (soft delete) data master program studi yang belum direferensikan",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_delete_study_program(
    actor_ctx: ManageStudyProgramAuth,
    _csrf: CsrfProtection,
    db: DatabaseSession,
    study_program_id: int = Path(..., ge=1),
) -> AdminStudyProgramMutationResponse:
    return await MasterDataService.delete_study_program(
        db,
        actor_id=actor_ctx.user.id,
        study_program_id=study_program_id,
    )


# ===========================================================================
# 4. Admin Master Data — Lokasi Kejadian (/api/v1/admin/meta/locations)
# ===========================================================================


@admin_master_router.get(
    "/locations",
    response_model=AdminLocationListResponse,
    status_code=status.HTTP_200_OK,
    summary="Daftar master lokasi kejadian terpaginasi (master.lokasi.manage)",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_list_locations(
    _actor_ctx: ManageLocationAuth,
    db: DatabaseSession,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
    search: Optional[str] = Query(None, max_length=150),
    status_filter: Optional[str] = Query(None, alias="status", max_length=20),
    include_deleted: bool = Query(False),
    sort_by: str = Query("id", max_length=40),
    sort_order: str = Query("asc", max_length=10),
) -> AdminLocationListResponse:
    return await MasterDataService.list_locations(
        db,
        page=page,
        limit=limit,
        search=search,
        status=status_filter,
        include_deleted=include_deleted,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@admin_master_router.get(
    "/locations/{location_id}",
    response_model=AdminLocationDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Detail master lokasi kejadian beserta ringkasan referensi",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_get_location_detail(
    _actor_ctx: ManageLocationAuth,
    db: DatabaseSession,
    location_id: int = Path(..., ge=1),
    include_deleted: bool = Query(False),
) -> AdminLocationDetailResponse:
    return await MasterDataService.get_location_detail(
        db,
        location_id,
        include_deleted=include_deleted,
    )


@admin_master_router.post(
    "/locations",
    response_model=AdminLocationMutationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Tambah data master lokasi kejadian baru",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_create_location(
    actor_ctx: ManageLocationAuth,
    _csrf: CsrfProtection,
    payload: LocationCreateRequest,
    db: DatabaseSession,
) -> AdminLocationMutationResponse:
    return await MasterDataService.create_location(
        db,
        actor_id=actor_ctx.user.id,
        payload=payload,
    )


@admin_master_router.patch(
    "/locations/{location_id}",
    response_model=AdminLocationMutationResponse,
    status_code=status.HTTP_200_OK,
    summary="Perbarui atau nonaktifkan/aktifkan data master lokasi kejadian",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_update_location(
    actor_ctx: ManageLocationAuth,
    _csrf: CsrfProtection,
    payload: LocationUpdateRequest,
    db: DatabaseSession,
    location_id: int = Path(..., ge=1),
) -> AdminLocationMutationResponse:
    return await MasterDataService.update_location(
        db,
        actor_id=actor_ctx.user.id,
        location_id=location_id,
        payload=payload,
    )


@admin_master_router.delete(
    "/locations/{location_id}",
    response_model=AdminLocationMutationResponse,
    status_code=status.HTTP_200_OK,
    summary="Arsipkan (soft delete) data master lokasi kejadian yang belum direferensikan",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_delete_location(
    actor_ctx: ManageLocationAuth,
    _csrf: CsrfProtection,
    db: DatabaseSession,
    location_id: int = Path(..., ge=1),
) -> AdminLocationMutationResponse:
    return await MasterDataService.delete_location(
        db,
        actor_id=actor_ctx.user.id,
        location_id=location_id,
    )


# ===========================================================================
# 5. Admin Master Data — Kategori Aspirasi (/api/v1/admin/meta/categories)
# ===========================================================================


@admin_master_router.get(
    "/categories",
    response_model=AdminCategoryListResponse,
    status_code=status.HTTP_200_OK,
    summary="Daftar master kategori aspirasi terpaginasi (master.kategori.manage)",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_list_categories(
    _actor_ctx: ManageCategoryAuth,
    db: DatabaseSession,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
    search: Optional[str] = Query(None, max_length=150),
    status_filter: Optional[str] = Query(None, alias="status", max_length=20),
    include_deleted: bool = Query(False),
    sort_by: str = Query("id", max_length=40),
    sort_order: str = Query("asc", max_length=10),
) -> AdminCategoryListResponse:
    return await MasterDataService.list_categories(
        db,
        page=page,
        limit=limit,
        search=search,
        status=status_filter,
        include_deleted=include_deleted,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@admin_master_router.get(
    "/categories/{category_id}",
    response_model=AdminCategoryDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Detail master kategori aspirasi beserta ringkasan referensi",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_get_category_detail(
    _actor_ctx: ManageCategoryAuth,
    db: DatabaseSession,
    category_id: int = Path(..., ge=1),
    include_deleted: bool = Query(False),
) -> AdminCategoryDetailResponse:
    return await MasterDataService.get_category_detail(
        db,
        category_id,
        include_deleted=include_deleted,
    )


@admin_master_router.post(
    "/categories",
    response_model=AdminCategoryMutationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Tambah data master kategori aspirasi baru",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_create_category(
    actor_ctx: ManageCategoryAuth,
    _csrf: CsrfProtection,
    payload: CategoryCreateRequest,
    db: DatabaseSession,
) -> AdminCategoryMutationResponse:
    return await MasterDataService.create_category(
        db,
        actor_id=actor_ctx.user.id,
        payload=payload,
    )


@admin_master_router.patch(
    "/categories/{category_id}",
    response_model=AdminCategoryMutationResponse,
    status_code=status.HTTP_200_OK,
    summary="Perbarui atau nonaktifkan/aktifkan data master kategori aspirasi",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_update_category(
    actor_ctx: ManageCategoryAuth,
    _csrf: CsrfProtection,
    payload: CategoryUpdateRequest,
    db: DatabaseSession,
    category_id: int = Path(..., ge=1),
) -> AdminCategoryMutationResponse:
    return await MasterDataService.update_category(
        db,
        actor_id=actor_ctx.user.id,
        category_id=category_id,
        payload=payload,
    )


@admin_master_router.delete(
    "/categories/{category_id}",
    response_model=AdminCategoryMutationResponse,
    status_code=status.HTTP_200_OK,
    summary="Arsipkan (soft delete) data master kategori aspirasi yang belum direferensikan",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_delete_category(
    actor_ctx: ManageCategoryAuth,
    _csrf: CsrfProtection,
    db: DatabaseSession,
    category_id: int = Path(..., ge=1),
) -> AdminCategoryMutationResponse:
    return await MasterDataService.delete_category(
        db,
        actor_id=actor_ctx.user.id,
        category_id=category_id,
    )


# ===========================================================================
# 6. Admin Master Data — Unit Tujuan (/api/v1/admin/meta/target-units)
# ===========================================================================


@admin_master_router.get(
    "/target-units",
    response_model=AdminTargetUnitListResponse,
    status_code=status.HTTP_200_OK,
    summary="Daftar master unit tujuan terpaginasi (master.unit_tujuan.manage)",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_list_target_units(
    _actor_ctx: ManageTargetUnitAuth,
    db: DatabaseSession,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
    search: Optional[str] = Query(None, max_length=150),
    status_filter: Optional[str] = Query(None, alias="status", max_length=20),
    include_deleted: bool = Query(False),
    sort_by: str = Query("id", max_length=40),
    sort_order: str = Query("asc", max_length=10),
) -> AdminTargetUnitListResponse:
    return await MasterDataService.list_target_units(
        db,
        page=page,
        limit=limit,
        search=search,
        status=status_filter,
        include_deleted=include_deleted,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@admin_master_router.get(
    "/target-units/{target_unit_id}",
    response_model=AdminTargetUnitDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Detail master unit tujuan beserta ringkasan referensi",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_get_target_unit_detail(
    _actor_ctx: ManageTargetUnitAuth,
    db: DatabaseSession,
    target_unit_id: int = Path(..., ge=1),
    include_deleted: bool = Query(False),
) -> AdminTargetUnitDetailResponse:
    return await MasterDataService.get_target_unit_detail(
        db,
        target_unit_id,
        include_deleted=include_deleted,
    )


@admin_master_router.post(
    "/target-units",
    response_model=AdminTargetUnitMutationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Tambah data master unit tujuan baru",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_create_target_unit(
    actor_ctx: ManageTargetUnitAuth,
    _csrf: CsrfProtection,
    payload: TargetUnitCreateRequest,
    db: DatabaseSession,
) -> AdminTargetUnitMutationResponse:
    return await MasterDataService.create_target_unit(
        db,
        actor_id=actor_ctx.user.id,
        payload=payload,
    )


@admin_master_router.patch(
    "/target-units/{target_unit_id}",
    response_model=AdminTargetUnitMutationResponse,
    status_code=status.HTTP_200_OK,
    summary="Perbarui atau nonaktifkan/aktifkan data master unit tujuan",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_update_target_unit(
    actor_ctx: ManageTargetUnitAuth,
    _csrf: CsrfProtection,
    payload: TargetUnitUpdateRequest,
    db: DatabaseSession,
    target_unit_id: int = Path(..., ge=1),
) -> AdminTargetUnitMutationResponse:
    return await MasterDataService.update_target_unit(
        db,
        actor_id=actor_ctx.user.id,
        target_unit_id=target_unit_id,
        payload=payload,
    )


@admin_master_router.delete(
    "/target-units/{target_unit_id}",
    response_model=AdminTargetUnitMutationResponse,
    status_code=status.HTTP_200_OK,
    summary="Arsipkan (soft delete) data master unit tujuan yang belum direferensikan",
    responses=_ADMIN_ERROR_RESPONSES,
)
async def admin_delete_target_unit(
    actor_ctx: ManageTargetUnitAuth,
    _csrf: CsrfProtection,
    db: DatabaseSession,
    target_unit_id: int = Path(..., ge=1),
) -> AdminTargetUnitMutationResponse:
    return await MasterDataService.delete_target_unit(
        db,
        actor_id=actor_ctx.user.id,
        target_unit_id=target_unit_id,
    )


router.include_router(public_meta_router)
router.include_router(internal_meta_router)
router.include_router(admin_master_router)
