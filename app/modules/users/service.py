import math
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    BadRequestException,
    ConflictException,
    ForbiddenException,
    NotFoundException,
    ValidationException,
)
from app.core.logging import get_logger
from app.core.response import build_pagination_meta
from app.core.security import hash_password
from app.modules.auth.repository import SessionRepository
from app.modules.rbac.constants import PermissionCode
from app.modules.rbac.repository import RbacRepository
from app.modules.rbac.service import AuthorizationContext
from app.modules.users.models import (
    ROLE_LABELS,
    KetersediaanPengurus,
    Pengguna,
    PeranPengguna,
    ProfilPengurus,
)
from app.modules.users.repository import UserRepository
from app.modules.users.schemas import (
    CreateUserRequest,
    ManagedUserResponse,
    StaffProfileInput,
    StaffProfileResponse,
    UpdateUserProfileRequest,
    UpdateUserRoleRequest,
    UpdateUserStatusRequest,
    UserDetailResponse,
    UserListResponse,
    UserMutationResponse,
)

logger = get_logger(__name__)

_DEFAULT_KOMISI = "Komisi I (Advokasi & Pengawasan)"
_STAFF_ROLES = frozenset({PeranPengguna.KOORDINATOR, PeranPengguna.ANGGOTA})


class UserManagementService:
    """Business logic and security guardrails for administrative user management."""

    @staticmethod
    def _serialize_user(user: Pengguna) -> ManagedUserResponse:
        profile = user.profil_pengurus
        profile_payload: Optional[StaffProfileResponse] = None
        if (
            profile is not None
            and profile.deleted_at is None
            and user.peran in _STAFF_ROLES
        ):
            profile_payload = StaffProfileResponse(
                komisi=profile.komisi,
                jabatan=profile.jabatan,
                fakultas=profile.fakultas,
                prodi=profile.prodi,
                spesialisasi=profile.spesialisasi_json,
                ketersediaan=profile.ketersediaan.value,
                kapasitas_maksimal=profile.kapasitas_maksimal,
            )

        return ManagedUserResponse(
            id=user.id,
            nama=user.nama,
            email=user.email,
            role=user.peran.value,
            role_label=ROLE_LABELS.get(user.peran, user.peran.value),
            nomor_induk=user.nomor_induk,
            status_aktif=user.status_aktif,
            created_at=user.created_at,
            updated_at=user.updated_at,
            profil_pengurus=profile_payload,
        )

    @staticmethod
    def _parse_role_filter(raw_role: Optional[str]) -> Optional[PeranPengguna]:
        if raw_role is None:
            return None
        cleaned = raw_role.strip().lower()
        if not cleaned or cleaned == "all":
            return None
        try:
            return PeranPengguna(cleaned)
        except ValueError as exc:
            raise BadRequestException(
                message="Parameter filter role tidak valid.",
                code="INVALID_ROLE_FILTER",
            ) from exc

    @staticmethod
    def _parse_status_filter(raw_status: Optional[str]) -> Optional[bool]:
        if raw_status is None:
            return None
        cleaned = raw_status.strip().lower()
        if not cleaned or cleaned == "all":
            return None
        if cleaned in {"active", "aktif", "true", "1"}:
            return True
        if cleaned in {"inactive", "nonaktif", "false", "0"}:
            return False
        raise BadRequestException(
            message="Parameter filter status tidak valid. Gunakan 'active', 'inactive', atau 'all'.",
            code="INVALID_STATUS_FILTER",
        )

    @staticmethod
    async def _require_target_user(session: AsyncSession, user_id: int) -> Pengguna:
        user = await UserRepository.get_by_id_with_profile(session, user_id)
        if user is None:
            raise NotFoundException(
                message="Pengguna tidak ditemukan.",
                code="USER_NOT_FOUND",
            )
        return user

    @staticmethod
    async def _resolve_valid_target_role(
        session: AsyncSession,
        raw_role: str,
    ) -> tuple[PeranPengguna, frozenset[str]]:
        normalized = (raw_role or "").strip().lower()
        try:
            enum_role = PeranPengguna(normalized)
        except ValueError as exc:
            raise NotFoundException(
                message="Role tujuan tidak ditemukan atau tidak aktif.",
                code="ROLE_NOT_FOUND",
            ) from exc

        role_known, role_permissions = await RbacRepository.get_active_role_permissions(
            session,
            enum_role.value,
        )
        if not role_known:
            raise NotFoundException(
                message="Role tujuan tidak ditemukan atau tidak aktif.",
                code="ROLE_NOT_FOUND",
            )
        return enum_role, role_permissions

    @staticmethod
    def _ensure_no_role_escalation(
        actor_ctx: AuthorizationContext,
        target_role: PeranPengguna,
        target_role_permissions: frozenset[str],
    ) -> None:
        is_super_admin_actor = (
            actor_ctx.role_code == PeranPengguna.SUPER_ADMIN.value
            and actor_ctx.has_permission(PermissionCode.USER_MANAGE)
        )
        if is_super_admin_actor:
            return

        if (
            target_role == PeranPengguna.SUPER_ADMIN
            or not target_role_permissions.issubset(actor_ctx.permissions)
        ):
            logger.warning(
                "Privilege escalation attempt blocked (actor_id=%d, actor_role=%s)",
                actor_ctx.user.id,
                actor_ctx.role_code,
            )
            raise ForbiddenException(
                message="Akses ditolak. Anda tidak dapat menetapkan role di luar batas kewenangan Anda.",
                code="FORBIDDEN_ROLE_ESCALATION",
            )

    @staticmethod
    async def _ensure_unique_identity(
        session: AsyncSession,
        *,
        email: Optional[str],
        nomor_induk: Optional[str],
        exclude_user_id: Optional[int] = None,
    ) -> None:
        if email is not None and await UserRepository.exists_by_email(
            session,
            email,
            exclude_user_id=exclude_user_id,
        ):
            raise ConflictException(
                message="Email sudah digunakan oleh pengguna lain.",
                code="EMAIL_ALREADY_EXISTS",
            )
        if nomor_induk is not None and await UserRepository.exists_by_nomor_induk(
            session,
            nomor_induk,
            exclude_user_id=exclude_user_id,
        ):
            raise ConflictException(
                message="NIM/NIK sudah digunakan oleh pengguna lain.",
                code="NIM_ALREADY_EXISTS",
            )

    @staticmethod
    def _apply_staff_profile(
        user: Pengguna,
        target_role: PeranPengguna,
        profile_input: Optional[StaffProfileInput],
    ) -> None:
        if target_role not in _STAFF_ROLES:
            if profile_input is not None:
                raise ValidationException(
                    message="Profil pengurus hanya dapat diisi untuk peran koordinator atau anggota.",
                    code="INVALID_STAFF_PROFILE",
                )
            return

        if profile_input is None:
            return

        default_jabatan = ROLE_LABELS.get(target_role, target_role.value)
        if user.profil_pengurus is None:
            user.profil_pengurus = ProfilPengurus(
                komisi=profile_input.komisi or _DEFAULT_KOMISI,
                jabatan=profile_input.jabatan or default_jabatan,
                fakultas=profile_input.fakultas,
                prodi=profile_input.prodi,
                spesialisasi_json=profile_input.spesialisasi,
                ketersediaan=profile_input.ketersediaan or KetersediaanPengurus.TERSEDIA,
                kapasitas_maksimal=profile_input.kapasitas_maksimal or 8,
            )
            return

        fields = profile_input.model_fields_set
        profile = user.profil_pengurus
        if "komisi" in fields and profile_input.komisi is not None:
            profile.komisi = profile_input.komisi
        if "jabatan" in fields and profile_input.jabatan is not None:
            profile.jabatan = profile_input.jabatan
        if "fakultas" in fields:
            profile.fakultas = profile_input.fakultas
        if "prodi" in fields:
            profile.prodi = profile_input.prodi
        if "spesialisasi" in fields:
            profile.spesialisasi_json = profile_input.spesialisasi
        if "ketersediaan" in fields and profile_input.ketersediaan is not None:
            profile.ketersediaan = profile_input.ketersediaan
        if "kapasitas_maksimal" in fields and profile_input.kapasitas_maksimal is not None:
            profile.kapasitas_maksimal = profile_input.kapasitas_maksimal

    @staticmethod
    async def _ensure_admin_continuity_before_losing_manage(
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        target_user: Pengguna,
        new_role_permissions: Optional[frozenset[str]] = None,
        deactivating: bool = False,
    ) -> None:
        if deactivating and target_user.id == actor_ctx.user.id:
            raise ConflictException(
                message="Anda tidak dapat menonaktifkan akun Anda sendiri.",
                code="CANNOT_DEACTIVATE_SELF",
            )

        _, current_perms = await RbacRepository.get_active_role_permissions(
            session,
            target_user.peran.value,
        )
        currently_has_manage = (
            target_user.status_aktif
            and PermissionCode.USER_MANAGE.value in current_perms
        )
        if not currently_has_manage:
            return

        loses_manage = deactivating or (
            new_role_permissions is not None
            and PermissionCode.USER_MANAGE.value not in new_role_permissions
        )
        if not loses_manage:
            return

        if not deactivating and target_user.id == actor_ctx.user.id:
            raise ConflictException(
                message="Anda tidak dapat menurunkan role Anda sendiri hingga kehilangan hak kelola pengguna.",
                code="CANNOT_DEMOTE_SELF",
            )

        active_managers = await UserRepository.count_active_users_with_permission(
            session,
            PermissionCode.USER_MANAGE.value,
        )
        if active_managers <= 1:
            raise ConflictException(
                message="Tidak dapat menonaktifkan atau menurunkan role pengelola pengguna aktif terakhir.",
                code="LAST_ADMIN_PROTECTED",
            )

    @classmethod
    async def list_users(
        cls,
        session: AsyncSession,
        *,
        page: int,
        limit: int,
        search: Optional[str],
        role: Optional[str],
        status: Optional[str],
    ) -> UserListResponse:
        parsed_role = cls._parse_role_filter(role)
        parsed_status = cls._parse_status_filter(status)

        users, total_items = await UserRepository.list_users(
            session,
            page=page,
            limit=limit,
            search=search,
            role=parsed_role,
            status_aktif=parsed_status,
        )
        return UserListResponse(
            data=[cls._serialize_user(user) for user in users],
            meta=build_pagination_meta(page, limit, total_items),
        )

    @classmethod
    async def get_user_detail(
        cls,
        session: AsyncSession,
        user_id: int,
    ) -> UserDetailResponse:
        user = await cls._require_target_user(session, user_id)
        return UserDetailResponse(user=cls._serialize_user(user))

    @classmethod
    async def create_user(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        payload: CreateUserRequest,
    ) -> UserMutationResponse:
        target_role, target_perms = await cls._resolve_valid_target_role(session, payload.role)
        cls._ensure_no_role_escalation(actor_ctx, target_role, target_perms)
        await cls._ensure_unique_identity(
            session,
            email=payload.email,
            nomor_induk=payload.nomor_induk,
        )

        new_user = Pengguna(
            nama=payload.nama,
            email=payload.email,
            kata_sandi=hash_password(payload.password),
            peran=target_role,
            nomor_induk=payload.nomor_induk,
            status_aktif=payload.status_aktif,
        )
        cls._apply_staff_profile(new_user, target_role, payload.profil_pengurus)

        session.add(new_user)
        await session.commit()
        created = await cls._require_target_user(session, new_user.id)

        logger.info(
            "USER_CREATED actor_id=%d target_user_id=%d role=%s status_aktif=%s",
            actor_ctx.user.id,
            created.id,
            created.peran.value,
            created.status_aktif,
        )
        return UserMutationResponse(
            user=cls._serialize_user(created),
            message="Pengguna baru berhasil dibuat.",
        )

    @classmethod
    async def update_user_profile(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        user_id: int,
        payload: UpdateUserProfileRequest,
    ) -> UserMutationResponse:
        target_user = await cls._require_target_user(session, user_id)
        fields = payload.model_fields_set

        email_to_check = payload.email if "email" in fields and payload.email is not None else None
        nim_to_check = (
            payload.nomor_induk
            if "nomor_induk" in fields and payload.nomor_induk is not None
            else None
        )
        await cls._ensure_unique_identity(
            session,
            email=email_to_check,
            nomor_induk=nim_to_check,
            exclude_user_id=target_user.id,
        )

        if "nama" in fields:
            if payload.nama is None:
                raise ValidationException("Nama tidak boleh kosong.", code="VALIDATION_ERROR")
            target_user.nama = payload.nama
        if "email" in fields:
            if payload.email is None:
                raise ValidationException("Email tidak boleh kosong.", code="VALIDATION_ERROR")
            target_user.email = payload.email
        if "nomor_induk" in fields:
            target_user.nomor_induk = payload.nomor_induk
        if "profil_pengurus" in fields:
            cls._apply_staff_profile(
                target_user,
                target_user.peran,
                payload.profil_pengurus,
            )

        await session.commit()
        updated = await cls._require_target_user(session, target_user.id)

        logger.info(
            "USER_PROFILE_UPDATED actor_id=%d target_user_id=%d fields=%s",
            actor_ctx.user.id,
            updated.id,
            ",".join(sorted(fields)),
        )
        return UserMutationResponse(
            user=cls._serialize_user(updated),
            message="Profil pengguna berhasil diperbarui.",
        )

    @classmethod
    async def change_user_role(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        user_id: int,
        payload: UpdateUserRoleRequest,
    ) -> UserMutationResponse:
        target_user = await cls._require_target_user(session, user_id)
        new_role, new_perms = await cls._resolve_valid_target_role(session, payload.role)
        cls._ensure_no_role_escalation(actor_ctx, new_role, new_perms)

        await cls._ensure_admin_continuity_before_losing_manage(
            session,
            actor_ctx=actor_ctx,
            target_user=target_user,
            new_role_permissions=new_perms,
            deactivating=False,
        )

        old_role = target_user.peran.value
        cls._apply_staff_profile(target_user, new_role, payload.profil_pengurus)
        target_user.peran = new_role

        revoked_count = 0
        if old_role != new_role.value:
            revoked_count = await SessionRepository.revoke_all_for_user(session, target_user.id)

        await session.commit()
        updated = await cls._require_target_user(session, target_user.id)

        logger.info(
            "USER_ROLE_CHANGED actor_id=%d target_user_id=%d old_role=%s new_role=%s revoked_sessions=%d",
            actor_ctx.user.id,
            updated.id,
            old_role,
            updated.peran.value,
            revoked_count,
        )
        return UserMutationResponse(
            user=cls._serialize_user(updated),
            message="Role pengguna berhasil diperbarui.",
        )

    @classmethod
    async def change_user_status(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        user_id: int,
        payload: UpdateUserStatusRequest,
    ) -> UserMutationResponse:
        target_user = await cls._require_target_user(session, user_id)

        if not payload.status_aktif:
            await cls._ensure_admin_continuity_before_losing_manage(
                session,
                actor_ctx=actor_ctx,
                target_user=target_user,
                deactivating=True,
            )

        old_status = target_user.status_aktif
        target_user.status_aktif = payload.status_aktif

        revoked_count = 0
        if not payload.status_aktif:
            revoked_count = await SessionRepository.revoke_all_for_user(session, target_user.id)

        await session.commit()
        updated = await cls._require_target_user(session, target_user.id)

        logger.info(
            "USER_STATUS_CHANGED actor_id=%d target_user_id=%d old_status=%s new_status=%s revoked_sessions=%d",
            actor_ctx.user.id,
            updated.id,
            old_status,
            updated.status_aktif,
            revoked_count,
        )
        status_label = "diaktifkan" if updated.status_aktif else "dinonaktifkan"
        return UserMutationResponse(
            user=cls._serialize_user(updated),
            message=f"Akun pengguna berhasil {status_label}.",
        )
