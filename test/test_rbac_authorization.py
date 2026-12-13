import asyncio
import json
from typing import Optional

from fastapi import Depends, Request
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.exceptions import ForbiddenException
from app.core.rate_limiter import default_rate_limiter
from app.core.security import create_access_token, decode_access_token, hash_password
from app.main import create_app
from app.models import Pengguna, PeranPengguna, Permission, Role, RolePermission
import app.models.session as db_session_mod
from app.modules.auth.dependencies import CurrentUser
from app.modules.rbac import (
    DEFAULT_ROLE_PERMISSION_MATRIX,
    PermissionCode,
    RbacService,
    require_any_permission,
    require_permissions,
    require_roles,
)
from app.modules.rbac.service import AuthorizationContext
from app.modules.users.repository import UserRepository

pytestmark = pytest.mark.usefixtures("seeded_test_db")


def _reset_limiter_sync() -> None:
    asyncio.run(default_rate_limiter.reset())


async def _run_isolated_db(coro_fn):
    """Execute DB operations against the centralized isolated test DB."""
    async with db_session_mod.AsyncSessionLocal() as session:
        return await coro_fn(session)


def _create_temp_user(
    *,
    email: str,
    nomor_induk: str,
    password: str,
    peran: PeranPengguna,
    status_aktif: bool = True,
) -> int:
    async def _op(session: AsyncSession) -> int:
        async with session.begin():
            await session.execute(delete(Pengguna).where(Pengguna.email == email))
            user = Pengguna(
                nama=f"Uji RBAC {peran.value}",
                email=email,
                kata_sandi=hash_password(password),
                peran=peran,
                nomor_induk=nomor_induk,
                status_aktif=status_aktif,
            )
            session.add(user)
            await session.flush()
            return int(user.id)

    return asyncio.run(_run_isolated_db(_op))


def _delete_temp_user(email: str) -> None:
    async def _op(session: AsyncSession) -> None:
        async with session.begin():
            await session.execute(delete(Pengguna).where(Pengguna.email == email))

    asyncio.run(_run_isolated_db(_op))


def _mount_rbac_test_routes(application) -> None:
    """Mount ephemeral RBAC test routes on a test FastAPI instance."""

    @application.get("/api/v1/_rbac-test/dashboard")
    async def _dashboard_route(
        ctx: AuthorizationContext = Depends(require_permissions(PermissionCode.DASHBOARD_VIEW)),
    ):
        return {"ok": True, "user_id": ctx.user.id, "role": ctx.role_code}

    @application.post("/api/v1/_rbac-test/aspirations/create")
    async def _create_aspiration_route(
        request: Request,
        ctx: AuthorizationContext = Depends(require_permissions(PermissionCode.ASPIRATION_CREATE)),
    ):
        _ = await request.body()
        return {"ok": True, "user_id": ctx.user.id, "role": ctx.role_code}

    @application.get("/api/v1/_rbac-test/aspirations/verify")
    async def _verify_aspiration_route(
        ctx: AuthorizationContext = Depends(require_permissions(PermissionCode.ASPIRATION_VERIFY)),
    ):
        return {"ok": True, "role": ctx.role_code}

    @application.get("/api/v1/_rbac-test/aspirations/resolve")
    async def _resolve_aspiration_route(
        ctx: AuthorizationContext = Depends(require_permissions(PermissionCode.ASPIRATION_RESOLVE)),
    ):
        return {"ok": True, "role": ctx.role_code}

    @application.get("/api/v1/_rbac-test/classification/validate")
    async def _validate_ml_route(
        ctx: AuthorizationContext = Depends(
            require_permissions(PermissionCode.CLASSIFICATION_VALIDATE)
        ),
    ):
        return {"ok": True, "role": ctx.role_code}

    @application.get("/api/v1/_rbac-test/reports/export")
    async def _export_report_route(
        ctx: AuthorizationContext = Depends(require_permissions(PermissionCode.REPORT_EXPORT)),
    ):
        return {"ok": True, "role": ctx.role_code}

    @application.get("/api/v1/_rbac-test/cases/own")
    async def _case_own_route(
        ctx: AuthorizationContext = Depends(require_permissions(PermissionCode.CASE_VIEW_OWN)),
    ):
        return {"ok": True, "role": ctx.role_code}

    @application.patch("/api/v1/_rbac-test/cases/update")
    async def _case_update_route(
        ctx: AuthorizationContext = Depends(require_permissions(PermissionCode.ASPIRATION_UPDATE)),
    ):
        return {"ok": True, "role": ctx.role_code}

    @application.get("/api/v1/_rbac-test/cases/any-access")
    async def _case_any_route(
        ctx: AuthorizationContext = Depends(
            require_any_permission(PermissionCode.ASPIRATION_VIEW, PermissionCode.CASE_VIEW_OWN)
        ),
    ):
        return {"ok": True, "role": ctx.role_code}

    @application.post("/api/v1/_rbac-test/users/manage")
    async def _user_manage_route(
        ctx: AuthorizationContext = Depends(require_permissions(PermissionCode.USER_MANAGE)),
    ):
        return {"ok": True, "role": ctx.role_code}

    @application.post("/api/v1/_rbac-test/coordinator-only")
    async def _coordinator_only_route(
        ctx: AuthorizationContext = Depends(require_roles(PeranPengguna.KOORDINATOR)),
    ):
        return {"ok": True, "role": ctx.role_code}

    @application.get("/api/v1/_rbac-test/auth-only")
    async def _auth_only_route(current_user: CurrentUser):
        return {"ok": True, "user_id": current_user.id}


def test_unauthenticated_and_revoked_access_rejected() -> None:
    """Unauthenticated, Bearer-only, and revoked sessions must receive 401 on protected endpoints."""
    _reset_limiter_sync()
    temp_email = "rbac.unauth@ums.ac.id"
    temp_pw = "RbacUnauth!2026"
    _create_temp_user(
        email=temp_email,
        nomor_induk="RBAC-001",
        password=temp_pw,
        peran=PeranPengguna.KOORDINATOR,
    )

    try:
        application = create_app()
        _mount_rbac_test_routes(application)

        with TestClient(application) as client:
            # 1. Anonymous requests must fail with 401
            for method, path in (
                ("GET", "/api/v1/auth/me"),
                ("GET", "/api/v1/_rbac-test/dashboard"),
                ("POST", "/api/v1/_rbac-test/coordinator-only"),
                ("GET", "/api/v1/_rbac-test/auth-only"),
            ):
                res = client.request(method, path)
                assert res.status_code == 401
                assert res.json()["code"] == "UNAUTHENTICATED"

            # 2. Login and verify access succeeds before logout
            login_res = client.post(
                "/api/v1/auth/login",
                json={"identifier": temp_email, "password": temp_pw},
            )
            assert login_res.status_code == 200
            set_cookies = login_res.headers.get_list("set-cookie")
            access_val = next(
                h.split(";", 1)[0].split("=", 1)[1]
                for h in set_cookies
                if h.startswith(f"{settings.ACCESS_COOKIE_NAME}=")
            )
            csrf_val = next(
                h.split(";", 1)[0].split("=", 1)[1]
                for h in set_cookies
                if h.startswith(f"{settings.CSRF_COOKIE_NAME}=")
            )

            assert client.get("/api/v1/_rbac-test/dashboard").status_code == 200

            # 3. Bearer header without cookie must be rejected
            client.cookies.clear()
            bearer_res = client.get(
                "/api/v1/_rbac-test/dashboard",
                headers={"Authorization": f"Bearer {access_val}"},
            )
            assert bearer_res.status_code == 401
            assert bearer_res.json()["code"] == "UNAUTHENTICATED"

            # 4. Logout revokes session -> replaying stolen cookie fails with 401 SESSION_REVOKED
            client.cookies.set(settings.ACCESS_COOKIE_NAME, access_val)
            client.cookies.set(settings.CSRF_COOKIE_NAME, csrf_val)
            logout_res = client.post(
                "/api/v1/auth/logout",
                headers={settings.CSRF_HEADER_NAME: csrf_val, "Origin": "http://localhost:3000"},
            )
            assert logout_res.status_code == 200

            client.cookies.clear()
            client.cookies.set(settings.ACCESS_COOKIE_NAME, access_val)
            replayed_res = client.get("/api/v1/_rbac-test/dashboard")
            assert replayed_res.status_code == 401
            assert replayed_res.json()["code"] == "SESSION_REVOKED"
    finally:
        _delete_temp_user(temp_email)


def test_role_permission_matrix_enforcement_and_case_ownership() -> None:
    """Verify full Role-Permission matrix, ORM Pengguna->Role->Permission relation, and ownership."""
    _reset_limiter_sync()
    application = create_app()
    _mount_rbac_test_routes(application)

    # Verify ORM relationship Pengguna -> Role -> Permission on live MySQL
    async def _verify_orm_relation() -> None:
        stmt = (
            select(Pengguna)
            .options(selectinload(Pengguna.rbac_role).selectinload(Role.permissions))
            .where(
                Pengguna.email.in_(
                    [
                        settings.SEED_COORDINATOR_EMAIL.strip().lower(),
                        settings.SEED_MEMBER_EMAIL.strip().lower(),
                        settings.SEED_STUDENT_EMAIL.strip().lower(),
                    ]
                )
            )
        )
        async def _op(session: AsyncSession) -> None:
            users = (await session.execute(stmt)).scalars().all()
            by_role = {u.peran: u for u in users}
            for seeded_role in (
                PeranPengguna.KOORDINATOR,
                PeranPengguna.ANGGOTA,
                PeranPengguna.MAHASISWA,
            ):
                expected_codes = DEFAULT_ROLE_PERMISSION_MATRIX[seeded_role.value]
                user_obj = by_role[seeded_role]
                assert user_obj.rbac_role is not None
                assert user_obj.rbac_role.kode == seeded_role.value
                loaded_codes = {p.kode for p in user_obj.rbac_role.permissions if p.is_active}
                assert loaded_codes == {c.value for c in expected_codes}

            # Verify super_admin role & granular governance permissions directly in DB
            super_role = (
                await session.execute(
                    select(Role)
                    .options(selectinload(Role.permissions))
                    .where(Role.kode == PeranPengguna.SUPER_ADMIN.value)
                )
            ).scalar_one()
            super_codes = {p.kode for p in super_role.permissions if p.is_active}
            assert super_codes == {
                c.value for c in DEFAULT_ROLE_PERMISSION_MATRIX[PeranPengguna.SUPER_ADMIN.value]
            }

        await _run_isolated_db(_op)

    asyncio.run(_verify_orm_relation())

    with TestClient(application) as client:
        # 1. Coordinator (Ketua Komisi I)
        assert (
            client.post(
                "/api/v1/auth/login",
                json={
                    "identifier": settings.SEED_COORDINATOR_EMAIL,
                    "password": settings.SEED_COORDINATOR_PASSWORD,
                },
            ).status_code
            == 200
        )
        for method, path in (
            ("GET", "/api/v1/_rbac-test/dashboard"),
            ("POST", "/api/v1/_rbac-test/aspirations/create"),
            ("GET", "/api/v1/_rbac-test/aspirations/verify"),
            ("GET", "/api/v1/_rbac-test/aspirations/resolve"),
            ("GET", "/api/v1/_rbac-test/classification/validate"),
            ("GET", "/api/v1/_rbac-test/reports/export"),
            ("GET", "/api/v1/_rbac-test/cases/own"),
            ("PATCH", "/api/v1/_rbac-test/cases/update"),
            ("GET", "/api/v1/_rbac-test/cases/any-access"),
            ("POST", "/api/v1/_rbac-test/coordinator-only"),
        ):
            assert client.request(method, path).status_code == 200

        # user.manage has no default grants in planning docs -> 403 even for coordinator
        coord_um = client.post("/api/v1/_rbac-test/users/manage")
        assert coord_um.status_code == 403
        assert coord_um.json()["code"] == "FORBIDDEN_PERMISSION"

        # 2. Commission Member (Anggota Komisi I)
        client.cookies.clear()
        assert (
            client.post(
                "/api/v1/auth/login",
                json={
                    "identifier": settings.SEED_MEMBER_EMAIL,
                    "password": settings.SEED_MEMBER_PASSWORD,
                },
            ).status_code
            == 200
        )
        for method, path in (
            ("POST", "/api/v1/_rbac-test/aspirations/create"),
            ("GET", "/api/v1/_rbac-test/cases/own"),
            ("PATCH", "/api/v1/_rbac-test/cases/update"),
            ("GET", "/api/v1/_rbac-test/cases/any-access"),
        ):
            assert client.request(method, path).status_code == 200

        for method, path, expected_code in (
            ("GET", "/api/v1/_rbac-test/dashboard", "FORBIDDEN_PERMISSION"),
            ("GET", "/api/v1/_rbac-test/aspirations/verify", "FORBIDDEN_PERMISSION"),
            ("GET", "/api/v1/_rbac-test/aspirations/resolve", "FORBIDDEN_PERMISSION"),
            ("GET", "/api/v1/_rbac-test/classification/validate", "FORBIDDEN_PERMISSION"),
            ("GET", "/api/v1/_rbac-test/reports/export", "FORBIDDEN_PERMISSION"),
            ("POST", "/api/v1/_rbac-test/users/manage", "FORBIDDEN_PERMISSION"),
            ("POST", "/api/v1/_rbac-test/coordinator-only", "FORBIDDEN_ROLE"),
        ):
            res = client.request(method, path)
            assert res.status_code == 403
            assert res.json()["code"] == expected_code

        # 3. Student (Mahasiswa)
        client.cookies.clear()
        assert (
            client.post(
                "/api/v1/auth/login",
                json={
                    "identifier": settings.SEED_STUDENT_EMAIL,
                    "password": settings.SEED_STUDENT_PASSWORD,
                },
            ).status_code
            == 200
        )
        assert client.post("/api/v1/_rbac-test/aspirations/create").status_code == 200
        for method, path in (
            ("GET", "/api/v1/_rbac-test/dashboard"),
            ("GET", "/api/v1/_rbac-test/cases/own"),
            ("PATCH", "/api/v1/_rbac-test/cases/update"),
            ("GET", "/api/v1/_rbac-test/cases/any-access"),
            ("GET", "/api/v1/_rbac-test/aspirations/verify"),
            ("POST", "/api/v1/_rbac-test/users/manage"),
        ):
            res = client.request(method, path)
            assert res.status_code == 403
            assert res.json()["code"] == "FORBIDDEN_PERMISSION"

    # 4. Object-level ownership helper checks
    coord_ctx = AuthorizationContext(
        user=Pengguna(id=1, nama="Koor", email="k@ums.ac.id", kata_sandi="x", peran=PeranPengguna.KOORDINATOR, status_aktif=True),
        role_code="koordinator",
        role_known=True,
        permissions=frozenset(c.value for c in DEFAULT_ROLE_PERMISSION_MATRIX["koordinator"]),
    )
    member_ctx = AuthorizationContext(
        user=Pengguna(id=2, nama="Anggota", email="a@ums.ac.id", kata_sandi="x", peran=PeranPengguna.ANGGOTA, status_aktif=True),
        role_code="anggota",
        role_known=True,
        permissions=frozenset(c.value for c in DEFAULT_ROLE_PERMISSION_MATRIX["anggota"]),
    )
    student_ctx = AuthorizationContext(
        user=Pengguna(id=3, nama="Mhs", email="m@ums.ac.id", kata_sandi="x", peran=PeranPengguna.MAHASISWA, status_aktif=True),
        role_code="mahasiswa",
        role_known=True,
        permissions=frozenset(c.value for c in DEFAULT_ROLE_PERMISSION_MATRIX["mahasiswa"]),
    )

    RbacService.ensure_case_access(coord_ctx, assignee_id=None, require_update=True)
    RbacService.ensure_case_access(coord_ctx, assignee_id=99, require_update=True)
    RbacService.ensure_case_access(member_ctx, assignee_id=2, require_update=True)

    with pytest.raises(ForbiddenException) as own_err:
        RbacService.ensure_case_access(member_ctx, assignee_id=1, require_update=False)
    assert own_err.value.code == "FORBIDDEN_CASE_OWNER"

    with pytest.raises(ForbiddenException) as unassigned_err:
        RbacService.ensure_case_access(member_ctx, assignee_id=None, require_update=False)
    assert unassigned_err.value.code == "FORBIDDEN_CASE_OWNER"

    with pytest.raises(ForbiddenException) as student_err:
        RbacService.ensure_case_access(student_ctx, assignee_id=3, require_update=False)
    assert student_err.value.code == "FORBIDDEN_PERMISSION"


def test_unknown_or_inactive_role_and_inactive_user_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unknown/inactive roles and inactive user accounts must fail closed without default access."""
    _reset_limiter_sync()
    temp_email = "rbac.failclosed@ums.ac.id"
    temp_pw = "RbacFailClosed!2026"
    user_id = _create_temp_user(
        email=temp_email,
        nomor_induk="RBAC-002",
        password=temp_pw,
        peran=PeranPengguna.ANGGOTA,
    )

    async def _set_user_active(flag: bool) -> None:
        async def _op(session: AsyncSession) -> None:
            async with session.begin():
                row = (await session.execute(select(Pengguna).where(Pengguna.id == user_id))).scalar_one()
                row.status_aktif = flag

        await _run_isolated_db(_op)

    async def _set_role_active(role_code: str, flag: bool) -> None:
        async def _op(session: AsyncSession) -> None:
            async with session.begin():
                role_row = (await session.execute(select(Role).where(Role.kode == role_code))).scalar_one()
                role_row.is_active = flag

        await _run_isolated_db(_op)

    try:
        application = create_app()
        _mount_rbac_test_routes(application)

        with TestClient(application) as client:
            assert (
                client.post(
                    "/api/v1/auth/login",
                    json={"identifier": temp_email, "password": temp_pw},
                ).status_code
                == 200
            )
            assert client.get("/api/v1/_rbac-test/cases/own").status_code == 200

            # 1. Deactivate user account -> protected RBAC routes & /me reject with 403 ACCOUNT_INACTIVE
            asyncio.run(_set_user_active(False))
            r_inact_me = client.get("/api/v1/auth/me")
            assert r_inact_me.status_code == 403
            assert r_inact_me.json()["code"] == "ACCOUNT_INACTIVE"

            r_inact_rbac = client.get("/api/v1/_rbac-test/cases/own")
            assert r_inact_rbac.status_code == 403
            assert r_inact_rbac.json()["code"] == "ACCOUNT_INACTIVE"

            asyncio.run(_set_user_active(True))
            assert client.get("/api/v1/_rbac-test/cases/own").status_code == 200

            # 2. Deactivate RBAC role row in DB -> fail closed (403)
            try:
                asyncio.run(_set_role_active("anggota", False))
                r_role_off = client.get("/api/v1/_rbac-test/cases/own")
                assert r_role_off.status_code == 403
                assert r_role_off.json()["code"] == "FORBIDDEN_PERMISSION"

                r_any_off = client.get("/api/v1/_rbac-test/cases/any-access")
                assert r_any_off.status_code == 403
                assert r_any_off.json()["code"] == "FORBIDDEN_PERMISSION"
            finally:
                asyncio.run(_set_role_active("anggota", True))

            assert client.get("/api/v1/_rbac-test/cases/own").status_code == 200

            # 3. Unknown role (e.g. unregistered 'ketua_dpm', 'admin', or 'ghost_role') -> fail closed 403
            original_get_user = UserRepository.get_by_id_with_profile

            for unknown_role in ("ketua_dpm", "sekretaris_jenderal", "admin", "ghost_role", ""):
                async def _user_with_unknown_role(session: AsyncSession, uid: int, _r=unknown_role):
                    real_user = await original_get_user(session, uid)
                    assert real_user is not None
                    # Detached transient copy carrying unrecognized role string
                    return Pengguna(
                        id=real_user.id,
                        nama=real_user.nama,
                        email=real_user.email,
                        kata_sandi=real_user.kata_sandi,
                        peran=_r,  # type: ignore[arg-type]
                        nomor_induk=real_user.nomor_induk,
                        status_aktif=True,
                        deleted_at=None,
                    )

                with monkeypatch.context() as mp:
                    mp.setattr(UserRepository, "get_by_id_with_profile", _user_with_unknown_role)
                    res_perm = client.post("/api/v1/_rbac-test/aspirations/create")
                    assert res_perm.status_code == 403
                    assert res_perm.json()["code"] == "FORBIDDEN_PERMISSION"

                    res_role = client.post("/api/v1/_rbac-test/coordinator-only")
                    assert res_role.status_code == 403
                    assert res_role.json()["code"] == "FORBIDDEN_ROLE"
    finally:
        _delete_temp_user(temp_email)


def test_privilege_escalation_via_request_or_tampered_jwt_blocked() -> None:
    """User cannot escalate role or permissions via request payload, headers, query, or JWT claims."""
    _reset_limiter_sync()
    temp_email = "rbac.escalate@ums.ac.id"
    temp_pw = "RbacEscalate!2026"
    user_id = _create_temp_user(
        email=temp_email,
        nomor_induk="RBAC-003",
        password=temp_pw,
        peran=PeranPengguna.MAHASISWA,
    )

    try:
        application = create_app()
        _mount_rbac_test_routes(application)

        with TestClient(application) as client:
            login_res = client.post(
                "/api/v1/auth/login",
                json={"identifier": temp_email, "password": temp_pw},
            )
            assert login_res.status_code == 200
            set_cookies = login_res.headers.get_list("set-cookie")
            access_val = next(
                h.split(";", 1)[0].split("=", 1)[1]
                for h in set_cookies
                if h.startswith(f"{settings.ACCESS_COOKIE_NAME}=")
            )
            sid = decode_access_token(access_val)["sid"]

            # 1. Spoofed body, query params, and headers while authenticated as mahasiswa
            res_body = client.post(
                "/api/v1/_rbac-test/coordinator-only?role=koordinator",
                json={"role": "koordinator", "peran": "koordinator", "permissions": ["dashboard.view"]},
                headers={
                    "X-Role": "koordinator",
                    "X-User-Role": "koordinator",
                    "X-Permissions": "dashboard.view,user.manage",
                },
            )
            assert res_body.status_code == 403
            assert res_body.json()["code"] == "FORBIDDEN_ROLE"

            # 2. Signed JWT bearing forged 'koordinator' role & admin permissions for a DB mahasiswa user
            forged_jwt = create_access_token(
                subject=str(user_id),
                claims={
                    "sid": sid,
                    "role": "koordinator",
                    "permissions": ["dashboard.view", "aspiration.verify", "user.manage"],
                },
            )
            client.cookies.set(settings.ACCESS_COOKIE_NAME, forged_jwt)

            res_forged_perm = client.get("/api/v1/_rbac-test/dashboard")
            assert res_forged_perm.status_code == 403
            assert res_forged_perm.json()["code"] == "FORBIDDEN_PERMISSION"

            res_forged_role = client.post("/api/v1/_rbac-test/coordinator-only")
            assert res_forged_role.status_code == 403
            assert res_forged_role.json()["code"] == "FORBIDDEN_ROLE"

            # /me also returns true DB role ('mahasiswa'), ignoring JWT role claim
            me_res = client.get("/api/v1/auth/me")
            assert me_res.status_code == 200
            assert me_res.json()["user"]["role"] == "mahasiswa"
    finally:
        _delete_temp_user(temp_email)


def test_live_db_role_and_permission_mutations_take_effect_immediately() -> None:
    """DB mutations to pengguna.peran, role_permissions, and permissions.is_active apply live."""
    _reset_limiter_sync()
    temp_email = "rbac.livemutation@ums.ac.id"
    temp_pw = "RbacLive!2026"
    user_id = _create_temp_user(
        email=temp_email,
        nomor_induk="RBAC-004",
        password=temp_pw,
        peran=PeranPengguna.ANGGOTA,
    )

    async def _set_user_role(new_role: PeranPengguna) -> None:
        async def _op(session: AsyncSession) -> None:
            async with session.begin():
                row = (await session.execute(select(Pengguna).where(Pengguna.id == user_id))).scalar_one()
                row.peran = new_role

        await _run_isolated_db(_op)

    async def _grant_or_revoke_role_perm(role_code: str, perm_code: str, *, grant: bool) -> None:
        async def _op(session: AsyncSession) -> None:
            async with session.begin():
                role_row = (await session.execute(select(Role).where(Role.kode == role_code))).scalar_one()
                perm_row = (
                    await session.execute(select(Permission).where(Permission.kode == perm_code))
                ).scalar_one()
                existing = (
                    await session.execute(
                        select(RolePermission).where(
                            RolePermission.role_id == role_row.id,
                            RolePermission.permission_id == perm_row.id,
                        )
                    )
                ).scalar_one_or_none()
                if grant and existing is None:
                    session.add(RolePermission(role_id=role_row.id, permission_id=perm_row.id))
                elif not grant and existing is not None:
                    await session.delete(existing)

        await _run_isolated_db(_op)

    async def _set_perm_active(perm_code: str, flag: bool) -> None:
        async def _op(session: AsyncSession) -> None:
            async with session.begin():
                perm_row = (
                    await session.execute(select(Permission).where(Permission.kode == perm_code))
                ).scalar_one()
                perm_row.is_active = flag

        await _run_isolated_db(_op)

    try:
        application = create_app()
        _mount_rbac_test_routes(application)

        with TestClient(application) as client:
            assert (
                client.post(
                    "/api/v1/auth/login",
                    json={"identifier": temp_email, "password": temp_pw},
                ).status_code
                == 200
            )
            assert client.get("/api/v1/_rbac-test/dashboard").status_code == 403
            assert client.get("/api/v1/_rbac-test/reports/export").status_code == 403
            assert client.get("/api/v1/_rbac-test/cases/own").status_code == 200

            # 1. Promote user role in DB without re-login -> gains dashboard.view immediately
            asyncio.run(_set_user_role(PeranPengguna.KOORDINATOR))
            r_promoted = client.get("/api/v1/_rbac-test/dashboard")
            assert r_promoted.status_code == 200
            assert r_promoted.json()["role"] == "koordinator"

            # Demote back to anggota -> immediately loses dashboard.view
            asyncio.run(_set_user_role(PeranPengguna.ANGGOTA))
            assert client.get("/api/v1/_rbac-test/dashboard").status_code == 403

            # 2. Mutate role_permissions table in DB -> grant report.export temporarily to anggota
            try:
                asyncio.run(
                    _grant_or_revoke_role_perm(
                        "anggota", PermissionCode.REPORT_EXPORT.value, grant=True
                    )
                )
                assert client.get("/api/v1/_rbac-test/reports/export").status_code == 200
            finally:
                asyncio.run(
                    _grant_or_revoke_role_perm(
                        "anggota", PermissionCode.REPORT_EXPORT.value, grant=False
                    )
                )
            assert client.get("/api/v1/_rbac-test/reports/export").status_code == 403

            # 3. Disable specific permission in permissions table -> immediately denied
            try:
                asyncio.run(_set_perm_active(PermissionCode.CASE_VIEW_OWN.value, False))
                assert client.get("/api/v1/_rbac-test/cases/own").status_code == 403
            finally:
                asyncio.run(_set_perm_active(PermissionCode.CASE_VIEW_OWN.value, True))
            assert client.get("/api/v1/_rbac-test/cases/own").status_code == 200
    finally:
        _delete_temp_user(temp_email)


def test_public_endpoints_accessible_and_error_responses_hide_internals() -> None:
    """Public endpoints stay accessible without login, and auth/RBAC errors leak zero internals."""
    _reset_limiter_sync()
    application = create_app()
    _mount_rbac_test_routes(application)

    sensitive_terms = (
        "role_permissions",
        "sesi_pengguna",
        "pengguna",
        "dashboard.view",
        "aspiration.verify",
        "user.manage",
        "SELECT ",
        "Traceback",
        "mysql",
    )

    with TestClient(application) as client:
        # 1. Public endpoints remain accessible without cookies
        assert client.get("/health").status_code == 200
        res_v1_health = client.get("/api/v1/health")
        assert res_v1_health.status_code == 200
        assert res_v1_health.json()["status"] == "healthy"

        # 2. Unauthenticated 401 format & zero internal leak
        res_401 = client.get("/api/v1/_rbac-test/dashboard")
        assert res_401.status_code == 401
        body_401 = res_401.json()
        assert set(body_401.keys()) == {"error", "code", "details"}
        assert body_401["details"] is None
        dumped_401 = json.dumps(body_401)
        for term in sensitive_terms:
            assert term not in dumped_401

        # 3. Public login remains open without prior auth
        login_res = client.post(
            "/api/v1/auth/login",
            json={
                "identifier": settings.SEED_STUDENT_EMAIL,
                "password": settings.SEED_STUDENT_PASSWORD,
            },
        )
        assert login_res.status_code == 200

        # 4. Forbidden 403 format & zero internal permission/DB leak
        for forbidden_res in (
            client.get("/api/v1/_rbac-test/dashboard"),
            client.post("/api/v1/_rbac-test/coordinator-only"),
        ):
            assert forbidden_res.status_code == 403
            body_403 = forbidden_res.json()
            assert set(body_403.keys()) == {"error", "code", "details"}
            assert body_403["details"] is None
            dumped_403 = json.dumps(body_403)
            for term in sensitive_terms:
                assert term not in dumped_403

        # 5. /auth/me and /auth/logout remain intact for authenticated student
        me_res = client.get("/api/v1/auth/me")
        assert me_res.status_code == 200
        assert me_res.json()["user"]["role"] == "mahasiswa"

        csrf_val = client.cookies.get(settings.CSRF_COOKIE_NAME)
        logout_res = client.post(
            "/api/v1/auth/logout",
            headers={settings.CSRF_HEADER_NAME: csrf_val, "Origin": "http://localhost:3000"},
        )
        assert logout_res.status_code == 200
        assert logout_res.json() == {"ok": True, "message": "Sesi berhasil diakhiri."}


def test_stage_c_commission_1_mvp_boundary_and_expansion_readiness() -> None:
    """Stage C: Enforce Commission I operational MVP boundary while preserving expansion hooks."""
    from app.core.exceptions import BadRequestException, ValidationException
    from app.modules.advocacy.service import AdvocacyService
    from app.modules.dashboard.repository import DashboardRepository
    from app.modules.rbac.constants import (
        MVP_OPERATIONAL_COMMISSION_LABEL,
        ORGANIZATIONAL_EXPANSION_ROADMAP,
        is_commission_in_mvp_scope,
    )
    from app.modules.users.models import KetersediaanPengurus, ProfilPengurus
    from app.modules.workflow.service import WorkflowService

    assert is_commission_in_mvp_scope(None) is True
    assert is_commission_in_mvp_scope("") is True
    assert is_commission_in_mvp_scope(MVP_OPERATIONAL_COMMISSION_LABEL) is True
    assert is_commission_in_mvp_scope("Komisi I") is True
    assert is_commission_in_mvp_scope("komisi_1") is True
    for outside in (
        "Komisi II",
        "Komisi II (Pendanaan)",
        "Komisi III (Perundang-undangan)",
        "Komisi IV (Eksternal)",
        "Ketua DPM UMS",
        "Sekretaris Jenderal DPM",
    ):
        assert is_commission_in_mvp_scope(outside) is False

    roadmap_codes = {code for code, _, _ in ORGANIZATIONAL_EXPANSION_ROADMAP}
    assert {"ketua_dpm", "sekjen_dpm", "komisi_1", "komisi_2", "komisi_3", "komisi_4"} <= roadmap_codes

    komisi2_email = "komisi2.outofscope@ums.ac.id"
    superadmin_email = "superadmin.stagec@ums.ac.id"
    komisi2_id = _create_temp_user(
        email=komisi2_email,
        peran=PeranPengguna.ANGGOTA,
        nomor_induk="K2-001",
        password="StageCPassword!2026",
    )
    superadmin_id = _create_temp_user(
        email=superadmin_email,
        peran=PeranPengguna.SUPER_ADMIN,
        nomor_induk="SA-001",
        password="StageCPassword!2026",
    )

    async def _attach_komisi2_profile(session: AsyncSession) -> None:
        async with session.begin():
            session.add(
                ProfilPengurus(
                    pengguna_id=komisi2_id,
                    komisi="Komisi II (Pendanaan)",
                    jabatan="Anggota Komisi II",
                    ketersediaan=KetersediaanPengurus.TERSEDIA,
                    kapasitas_maksimal=8,
                )
            )

    async def _verify_boundaries(session: AsyncSession) -> None:
        staff = await DashboardRepository.get_active_commission_staff(session)
        staff_ids = {int(u.id) for u in staff}
        assert komisi2_id not in staff_ids
        assert superadmin_id not in staff_ids

        with pytest.raises(ValidationException) as pic_scope_err:
            await WorkflowService._resolve_valid_pic(session, komisi2_id)
        assert pic_scope_err.value.code == "INVALID_PIC_COMMISSION_SCOPE"

        with pytest.raises(ValidationException) as pic_role_err:
            await WorkflowService._resolve_valid_pic(session, superadmin_id)
        assert pic_role_err.value.code == "INVALID_PIC_ROLE"

        with pytest.raises(BadRequestException) as leader_scope_err:
            await AdvocacyService._resolve_valid_pimpinan(session, komisi2_id)
        assert leader_scope_err.value.code == "INVALID_AUDIENCE_LEADER"

        with pytest.raises(BadRequestException) as leader_role_err:
            await AdvocacyService._resolve_valid_pimpinan(session, superadmin_id)
        assert leader_role_err.value.code == "INVALID_AUDIENCE_LEADER"

    try:
        asyncio.run(_run_isolated_db(_attach_komisi2_profile))
        asyncio.run(_run_isolated_db(_verify_boundaries))
    finally:
        _delete_temp_user(komisi2_email)
        _delete_temp_user(superadmin_email)
