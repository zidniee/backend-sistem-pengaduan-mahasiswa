from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Path, Query, status

from app.models.dependencies import DatabaseSession
from app.modules.auth.cookies import require_csrf
from app.modules.rbac import AuthorizationContext, PermissionCode, require_permissions
from app.modules.users.schemas import (
    CreateUserRequest,
    UpdateUserProfileRequest,
    UpdateUserRoleRequest,
    UpdateUserStatusRequest,
    UserDetailResponse,
    UserListResponse,
    UserMutationResponse,
)
from app.modules.users.service import UserManagementService

router = APIRouter(prefix="/users", tags=["User Management"])

ManageUsersAuth = Annotated[
    AuthorizationContext,
    Depends(require_permissions(PermissionCode.USER_MANAGE)),
]
CsrfProtection = Annotated[None, Depends(require_csrf)]


@router.get(
    "",
    response_model=UserListResponse,
    status_code=status.HTTP_200_OK,
    summary="Daftar pengguna terpaginasi dengan pencarian dan filter",
)
async def list_users(
    _actor_ctx: ManageUsersAuth,
    db: DatabaseSession,
    page: int = Query(1, ge=1, description="Nomor halaman (mulai dari 1)"),
    limit: int = Query(10, ge=1, le=100, description="Jumlah item per halaman (maks 100)"),
    search: Optional[str] = Query(None, max_length=150, description="Cari nama, email, atau NIM/NIK"),
    role: Optional[str] = Query(None, max_length=50, description="Filter berdasarkan kode role"),
    status_filter: Optional[str] = Query(
        None,
        alias="status",
        max_length=20,
        description="Filter status akun: active, inactive, atau all",
    ),
) -> UserListResponse:
    """List non-deleted users with pagination, search, role, and status filters."""
    return await UserManagementService.list_users(
        db,
        page=page,
        limit=limit,
        search=search,
        role=role,
        status=status_filter,
    )


@router.get(
    "/{user_id}",
    response_model=UserDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Detail pengguna berdasarkan ID",
)
async def get_user_detail(
    _actor_ctx: ManageUsersAuth,
    db: DatabaseSession,
    user_id: int = Path(..., ge=1, description="ID unik pengguna"),
) -> UserDetailResponse:
    """Retrieve sanitized user details and staff profile by user ID."""
    return await UserManagementService.get_user_detail(db, user_id)


@router.post(
    "",
    response_model=UserMutationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Buat akun pengguna baru",
)
async def create_user(
    actor_ctx: ManageUsersAuth,
    _csrf: CsrfProtection,
    payload: CreateUserRequest,
    db: DatabaseSession,
) -> UserMutationResponse:
    """Create a managed user account with Argon2id hashing and role validation."""
    return await UserManagementService.create_user(
        db,
        actor_ctx=actor_ctx,
        payload=payload,
    )


@router.patch(
    "/{user_id}",
    response_model=UserMutationResponse,
    status_code=status.HTTP_200_OK,
    summary="Perbarui profil pengguna tanpa mengubah password, role, atau permission",
)
async def update_user_profile(
    actor_ctx: ManageUsersAuth,
    _csrf: CsrfProtection,
    payload: UpdateUserProfileRequest,
    db: DatabaseSession,
    user_id: int = Path(..., ge=1, description="ID unik pengguna"),
) -> UserMutationResponse:
    """Update allowed profile attributes while rejecting credential or privilege fields."""
    return await UserManagementService.update_user_profile(
        db,
        actor_ctx=actor_ctx,
        user_id=user_id,
        payload=payload,
    )


@router.put(
    "/{user_id}/role",
    response_model=UserMutationResponse,
    status_code=status.HTTP_200_OK,
    summary="Ubah role pengguna secara terkontrol",
)
async def change_user_role(
    actor_ctx: ManageUsersAuth,
    _csrf: CsrfProtection,
    payload: UpdateUserRoleRequest,
    db: DatabaseSession,
    user_id: int = Path(..., ge=1, description="ID unik pengguna"),
) -> UserMutationResponse:
    """Change target user role with escalation/lockout guards and session revocation."""
    return await UserManagementService.change_user_role(
        db,
        actor_ctx=actor_ctx,
        user_id=user_id,
        payload=payload,
    )


@router.patch(
    "/{user_id}/status",
    response_model=UserMutationResponse,
    status_code=status.HTTP_200_OK,
    summary="Aktifkan atau nonaktifkan akun pengguna",
)
async def change_user_status(
    actor_ctx: ManageUsersAuth,
    _csrf: CsrfProtection,
    payload: UpdateUserStatusRequest,
    db: DatabaseSession,
    user_id: int = Path(..., ge=1, description="ID unik pengguna"),
) -> UserMutationResponse:
    """Activate or deactivate target user and revoke active sessions on deactivation."""
    return await UserManagementService.change_user_status(
        db,
        actor_ctx=actor_ctx,
        user_id=user_id,
        payload=payload,
    )
