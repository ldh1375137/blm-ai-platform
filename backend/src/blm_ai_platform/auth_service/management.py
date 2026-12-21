"""员工、平级部门和内置角色维护，所有读取均按当前身份生成数据过滤条件"""

import secrets
from typing import Annotated, Literal

import anyio
import sqlalchemy as sa
from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from blm_ai_platform.auth_service.models import (
    auth_audit, auth_department, auth_managed_department, auth_role, auth_user_role, local_credential, platform_user,
)
from blm_ai_platform.auth_service.passwords import hash_password
from blm_ai_platform.auth_service.permissions import audit_change, lock_admin, modification
from blm_ai_platform.auth_service.routes import Account, CurrentAccount, Database, password_workers
from blm_ai_platform.shared.browser_auth import protect_browser_request
from blm_ai_platform.shared.errors import AppError


router = APIRouter(prefix="/api/v1", tags=["identity-management"], dependencies=[Depends(protect_browser_request)])
ObjectId = Annotated[int, Field(gt=0, le=2**63 - 1)]
PathId = Annotated[int, Path(gt=0, le=2**63 - 1)]


class VersionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    version: int = Field(ge=0)


class UserUpdate(VersionInput):
    display_name: str = Field(min_length=1, max_length=100)
    department_id: int = Field(default=0, ge=0, le=2**63 - 1)
    status: Literal[0, 1]

    @field_validator("display_name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("姓名不能为空白")
        return value.strip()


class RoleAssignment(VersionInput):
    role_ids: list[Annotated[int, Field(gt=0, le=2**31 - 1)]] = Field(min_length=1, max_length=100)
    managed_department_ids: list[ObjectId] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def validate_scope(self):
        if len(set(self.role_ids)) != len(self.role_ids):
            raise ValueError("角色不能重复")
        if len(set(self.managed_department_ids)) != len(self.managed_department_ids):
            raise ValueError("管理部门不能重复")
        if (2 in self.role_ids) != bool(self.managed_department_ids):
            raise ValueError("部门负责人必须明确分配部门，其他角色不能携带部门管理范围")
        return self


class ResetPassword(VersionInput):
    new_password: SecretStr = Field(min_length=1, max_length=128, repr=False)


class DepartmentInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("部门名不能为空白")
        return value.strip()


class DepartmentUpdate(DepartmentInput, VersionInput):
    status: Literal[0, 1]


class UserRecord(BaseModel):
    id: str
    username: str
    display_name: str
    department_id: str
    status: int
    role_ids: list[int]
    managed_department_ids: list[str]
    version: int


class UserPage(BaseModel):
    items: list[UserRecord]
    total: int
    page: int
    page_size: int


class DepartmentRecord(BaseModel):
    id: str
    name: str
    status: int
    version: int


class RoleRecord(BaseModel):
    id: int
    name: str
    permissions: list[str]
    data_scope: str


class AuditRecord(BaseModel):
    id: str
    action: str
    target_id: str
    actor_id: str
    actor_name: str
    created_at: str
    request_id: str
    details: dict | None


def require_permission(account: Account, permission: str) -> None:
    if permission not in account.permissions:
        raise AppError(403, "permission_denied", "当前账号没有此操作权限")


def user_scope(account: Account):
    company = (platform_user.c.tenant_id == 0) & (platform_user.c.is_deleted == 0)
    if 4 in account.role_ids:
        return company
    own = platform_user.c.id == account.id
    if 2 in account.role_ids and account.managed_department_ids:
        own = sa.or_(own, platform_user.c.department_id.in_(account.managed_department_ids))
    return company & own


async def lock_target(session: AsyncSession, account: Account, user_id: int, version: int):
    await lock_admin(session, account)
    row = (await session.execute(sa.select(platform_user).where(
        platform_user.c.id == user_id, platform_user.c.tenant_id == 0, platform_user.c.is_deleted == 0,
    ).with_for_update())).mappings().one_or_none()
    if row is None:
        raise AppError(404, "user_not_found", "员工不存在")
    if row["lock_version"] != version:
        raise AppError(409, "user_changed", "员工资料已变更，请刷新后再操作")
    return row


async def revoke_sessions(session: AsyncSession, account: Account, user_id: int) -> None:
    await session.execute(local_credential.update().where(
        local_credential.c.user_id == user_id, local_credential.c.tenant_id == 0, local_credential.c.is_deleted == 0,
    ).values(session_version=local_credential.c.session_version + 1,
             lock_version=local_credential.c.lock_version + 1, **modification(account)))


@router.get("/users", summary="按本人、明确管理部门或公司范围分页读取员工，不返回密码凭据")
async def list_users(
    account: CurrentAccount, session: Database,
    page: Annotated[int, Query(ge=1, le=100000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 20,
    username_prefix: Annotated[str, Query(max_length=64)] = "",
    department_id: Annotated[int | None, Query(ge=0, le=2**63 - 1)] = None,
) -> UserPage:
    require_permission(account, "user:read")
    condition = user_scope(account)
    if username_prefix:
        condition &= platform_user.c.username.startswith(username_prefix.lower(), autoescape=True)
    if department_id is not None:
        condition &= platform_user.c.department_id == department_id
    total = await session.scalar(sa.select(sa.func.count()).select_from(platform_user).where(condition))
    rows = (await session.execute(sa.select(platform_user.c.id, platform_user.c.username, platform_user.c.display_name,
        platform_user.c.department_id, platform_user.c.status, platform_user.c.lock_version)
        .where(condition).order_by(platform_user.c.username, platform_user.c.id)
        .offset((page - 1) * page_size).limit(page_size))).mappings().all()
    ids = [row["id"] for row in rows]
    roles: dict[int, list[int]] = {value: [] for value in ids}
    managed: dict[int, list[str]] = {value: [] for value in ids}
    if ids:
        for user_id, role_id in (await session.execute(sa.select(auth_user_role.c.user_id, auth_user_role.c.role_id)
            .where(auth_user_role.c.user_id.in_(ids), auth_user_role.c.tenant_id == 0,
                   auth_user_role.c.is_deleted == 0).order_by(auth_user_role.c.role_id))).all():
            roles[user_id].append(role_id)
        for user_id, dept_id in (await session.execute(sa.select(
            auth_managed_department.c.user_id, auth_managed_department.c.department_id).where(
            auth_managed_department.c.user_id.in_(ids), auth_managed_department.c.tenant_id == 0,
            auth_managed_department.c.is_deleted == 0).order_by(auth_managed_department.c.department_id))).all():
            if account.admin or account.id == user_id:
                managed[user_id].append(str(dept_id))
    return UserPage(items=[UserRecord(
        id=str(row["id"]), username=row["username"], display_name=row["display_name"],
        department_id=str(row["department_id"]), status=row["status"], role_ids=roles[row["id"]],
        managed_department_ids=managed[row["id"]], version=row["lock_version"],
    ) for row in rows], total=total or 0, page=page, page_size=page_size)


@router.put("/users/{user_id}", summary="管理员修改姓名、部门及状态；状态变化使旧会话失效", status_code=204)
async def update_user(user_id: PathId, body: UserUpdate, account: CurrentAccount, session: Database) -> None:
    require_permission(account, "user:manage")
    row = await lock_target(session, account, user_id, body.version)
    if user_id == account.id and body.status == 0:
        raise AppError(409, "self_disable_forbidden", "不能停用当前登录管理员")
    if body.department_id:
        department = await session.scalar(sa.select(auth_department.c.id).where(
            auth_department.c.id == body.department_id, auth_department.c.tenant_id == 0,
            auth_department.c.is_deleted == 0, auth_department.c.status == 1,
        ).with_for_update())
        if department is None:
            raise AppError(422, "department_unavailable", "请选择有效部门")
    await session.execute(platform_user.update().where(platform_user.c.id == user_id).values(
        display_name=body.display_name, department_id=body.department_id, status=body.status,
        lock_version=platform_user.c.lock_version + 1, **modification(account),
    ))
    if row["status"] != body.status or row["department_id"] != body.department_id:
        await revoke_sessions(session, account, user_id)
    await audit_change(session, account, "user:update", user_id, {
        "old_status": row["status"], "status": body.status,
        "old_department_id": str(row["department_id"]), "department_id": str(body.department_id),
        "display_name_changed": row["display_name"] != body.display_name,
    })
    await session.commit()


@router.put("/users/{user_id}/roles", summary="分配已启用角色与明确部门范围；撤销旧会话", status_code=204)
async def assign_roles(user_id: PathId, body: RoleAssignment, account: CurrentAccount, session: Database) -> None:
    require_permission(account, "role:assign")
    await lock_target(session, account, user_id, body.version)
    if user_id == account.id and 4 not in body.role_ids:
        raise AppError(409, "self_demote_forbidden", "不能移除当前登录管理员的平台管理员角色")
    available_roles = set((await session.scalars(sa.select(auth_role.c.id).where(
        auth_role.c.id.in_(body.role_ids), auth_role.c.tenant_id == 0,
        auth_role.c.is_deleted == 0, auth_role.c.status == 1,
    ).with_for_update())).all())
    if available_roles != set(body.role_ids):
        raise AppError(422, "role_unavailable", "角色不存在或已停用")
    if body.managed_department_ids:
        existing = set((await session.scalars(sa.select(auth_department.c.id).where(
            auth_department.c.id.in_(body.managed_department_ids), auth_department.c.tenant_id == 0,
            auth_department.c.is_deleted == 0, auth_department.c.status == 1,
        ).with_for_update())).all())
        if existing != set(body.managed_department_ids):
            raise AppError(422, "department_unavailable", "管理范围包含不存在或已停用的部门")
    old_roles = list((await session.scalars(sa.select(auth_user_role.c.role_id).where(
        auth_user_role.c.user_id == user_id, auth_user_role.c.tenant_id == 0,
    ).with_for_update())).all())
    old_departments = list((await session.scalars(sa.select(auth_managed_department.c.department_id).where(
        auth_managed_department.c.user_id == user_id, auth_managed_department.c.tenant_id == 0,
    ).with_for_update())).all())
    for table in (auth_user_role, auth_managed_department):
        await session.execute(table.delete().where(table.c.user_id == user_id, table.c.tenant_id == 0))
    audit = {"create_user_id": account.id, "create_user_name": account.username,
             "modify_user_id": account.id, "modify_user_name": account.username}
    await session.execute(auth_user_role.insert(), [
        {"id": secrets.randbelow(2**63 - 1) + 1, "user_id": user_id, "role_id": value, **audit}
        for value in body.role_ids
    ])
    if body.managed_department_ids:
        await session.execute(auth_managed_department.insert(), [
            {"id": secrets.randbelow(2**63 - 1) + 1, "user_id": user_id, "department_id": value, **audit}
            for value in body.managed_department_ids
        ])
    await session.execute(platform_user.update().where(platform_user.c.id == user_id).values(
        admin=int(4 in body.role_ids), lock_version=platform_user.c.lock_version + 1, **modification(account),
    ))
    await revoke_sessions(session, account, user_id)
    await audit_change(session, account, "user:roles", user_id, {
        "old_role_ids": old_roles, "role_ids": body.role_ids,
        "old_managed_department_ids": [str(value) for value in old_departments],
        "managed_department_ids": [str(value) for value in body.managed_department_ids],
    })
    await session.commit()


@router.post("/users/{user_id}/password", summary="管理员重置其他员工密码并撤销全部旧会话", status_code=204)
async def reset_password(user_id: PathId, body: ResetPassword, account: CurrentAccount, session: Database) -> None:
    require_permission(account, "user:manage")
    if user_id == account.id:
        raise AppError(409, "self_reset_forbidden", "请在账号与安全页面验证当前密码后改密")
    password_hash = await anyio.to_thread.run_sync(
        hash_password, body.new_password.get_secret_value(), limiter=password_workers,
    )
    await lock_target(session, account, user_id, body.version)
    result = await session.execute(local_credential.update().where(
        local_credential.c.user_id == user_id, local_credential.c.tenant_id == 0,
        local_credential.c.is_deleted == 0,
    ).values(password_hash=password_hash, session_version=local_credential.c.session_version + 1,
             password_changed_at=sa.func.utc_timestamp(), lock_version=local_credential.c.lock_version + 1,
             **modification(account)))
    if result.rowcount != 1:
        raise AppError(409, "local_credential_missing", "该员工没有可重置的本地凭据")
    await session.execute(platform_user.update().where(platform_user.c.id == user_id).values(
        lock_version=platform_user.c.lock_version + 1, **modification(account),
    ))
    await audit_change(session, account, "user:password:reset", user_id, {})
    await session.commit()


@router.get("/departments", summary="按当前公司、本部门及明确管理范围读取部门")
async def list_departments(account: CurrentAccount, session: Database) -> list[DepartmentRecord]:
    require_permission(account, "department:read")
    condition = (auth_department.c.tenant_id == 0) & (auth_department.c.is_deleted == 0)
    if not account.admin:
        condition &= auth_department.c.id.in_({account.department_id, *account.managed_department_ids} - {0})
    rows = (await session.execute(sa.select(auth_department).where(condition).order_by(auth_department.c.name))).mappings()
    return [DepartmentRecord(id=str(row["id"]), name=row["name"], status=row["status"],
                             version=row["lock_version"]) for row in rows]


@router.post("/departments", summary="平台管理员创建平级部门", status_code=201)
async def create_department(body: DepartmentInput, account: CurrentAccount, session: Database) -> DepartmentRecord:
    require_permission(account, "department:manage")
    await lock_admin(session, account)
    department_id = secrets.randbelow(2**63 - 1) + 1
    try:
        await session.execute(auth_department.insert().values(
            id=department_id, name=body.name, create_user_id=account.id, create_user_name=account.username,
            **modification(account),
        ))
        await audit_change(session, account, "department:create", department_id, {})
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise AppError(409, "department_conflict", "部门名称已存在") from None
    return DepartmentRecord(id=str(department_id), name=body.name, status=1, version=0)


@router.put("/departments/{department_id}", summary="修改部门名称或状态，停用前必须移出员工和负责人范围", status_code=204)
async def update_department(
    department_id: PathId, body: DepartmentUpdate, account: CurrentAccount, session: Database,
) -> None:
    require_permission(account, "department:manage")
    await lock_admin(session, account)
    row = (await session.execute(sa.select(auth_department).where(
        auth_department.c.id == department_id, auth_department.c.tenant_id == 0, auth_department.c.is_deleted == 0,
    ).with_for_update())).mappings().one_or_none()
    if row is None:
        raise AppError(404, "department_not_found", "部门不存在")
    if row["lock_version"] != body.version:
        raise AppError(409, "department_changed", "部门已变更，请刷新后再操作")
    if body.status == 0:
        member = await session.scalar(sa.select(platform_user.c.id).where(
            platform_user.c.department_id == department_id, platform_user.c.tenant_id == 0,
            platform_user.c.is_deleted == 0,
        ).limit(1).with_for_update())
        manager = await session.scalar(sa.select(auth_managed_department.c.id).where(
            auth_managed_department.c.department_id == department_id, auth_managed_department.c.tenant_id == 0,
            auth_managed_department.c.is_deleted == 0,
        ).limit(1).with_for_update())
        if member is not None or manager is not None:
            raise AppError(409, "department_in_use", "请先移出部门员工并解除负责人管理范围，再停用部门")
    try:
        await session.execute(auth_department.update().where(auth_department.c.id == department_id).values(
            name=body.name, status=body.status, lock_version=auth_department.c.lock_version + 1, **modification(account),
        ))
        await audit_change(session, account, "department:update", department_id,
                           {"old_status": row["status"], "status": body.status, "name_changed": row["name"] != body.name})
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise AppError(409, "department_conflict", "部门名称已存在") from None


@router.get("/roles", summary="读取启用角色，不授予模型使用资格")
async def list_roles(account: CurrentAccount, session: Database) -> list[RoleRecord]:
    from blm_ai_platform.auth_service.system_models import role_permission
    rows = (await session.execute(sa.select(auth_role).where(
        auth_role.c.tenant_id == 0, auth_role.c.is_deleted == 0, auth_role.c.status == 1,
    ).order_by(auth_role.c.id))).mappings().all()
    permissions = (await session.execute(sa.select(role_permission.c.role_id, role_permission.c.permission).where(
        role_permission.c.tenant_id == 0, role_permission.c.is_deleted == 0,
    ))).all()
    scopes = {2: "本人及明确管理部门的员工资料", 4: "公司账号与配置；不含聊天正文"}
    return [RoleRecord(id=row["id"], name=row["name"],
        permissions=sorted(permission for role_id, permission in permissions if role_id == row["id"]),
        data_scope=scopes.get(row["id"], "本人；业务资源另行审批授权")) for row in rows]


@router.get("/identity-audits", summary="分页读取公司身份管理审计，不返回密码或聊天正文")
async def list_audits(
    account: CurrentAccount, session: Database,
    page: Annotated[int, Query(ge=1, le=100000)] = 1,
) -> list[AuditRecord]:
    require_permission(account, "audit:read")
    rows = (await session.execute(sa.select(auth_audit).where(
        auth_audit.c.tenant_id == 0, auth_audit.c.is_deleted == 0,
    ).order_by(auth_audit.c.create_date.desc(), auth_audit.c.id.desc()).offset((page - 1) * 20).limit(20))).mappings()
    return [AuditRecord(
        id=str(row["id"]), action=row["action"], target_id=str(row["target_id"]),
        actor_id=str(row["create_user_id"]), actor_name=row["create_user_name"],
        created_at=row["create_date"].isoformat() + "Z", request_id=row["request_id"], details=row["details"],
    ) for row in rows]
