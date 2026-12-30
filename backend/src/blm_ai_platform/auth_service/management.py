"""历史本地账号与飞书目录只读查询及中台角色分配，所有读取均按当前身份生成数据过滤条件"""

import secrets
from datetime import UTC, datetime
from blm_ai_platform.auth_service.governance_models import delegation
from blm_ai_platform.shared.authorization import require_capability

from typing import Annotated

import sqlalchemy as sa
from sqlalchemy.dialects.mysql import insert
from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from blm_ai_platform.auth_service.models import (
    auth_audit, auth_department, auth_managed_department, auth_role, auth_user_department, auth_user_role,
    feishu_department, platform_user,
)
from blm_ai_platform.auth_service.permissions import audit_change, lock_admin, modification
from blm_ai_platform.auth_service.system_models import dict_item, dict_type, operation_resource, system_menu
from blm_ai_platform.auth_service.routes import Account, CurrentAccount, Database
from blm_ai_platform.shared.browser_auth import protect_browser_request
from blm_ai_platform.shared.errors import AppError


router = APIRouter(prefix="/api/v1", tags=["identity-management"], dependencies=[Depends(protect_browser_request)])
ObjectId = Annotated[int, Field(gt=0, le=2**63 - 1)]
PathId = Annotated[int, Path(gt=0, le=2**63 - 1)]


class VersionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    version: int = Field(ge=0)


class RoleAssignment(VersionInput):
    role_ids: list[Annotated[int, Field(gt=0, le=2**63 - 1)]] = Field(min_length=1, max_length=100)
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


class UserRecord(BaseModel):
    id: str
    username: str
    display_name: str
    department_id: str
    status: int
    role_ids: list[int | str]
    managed_department_ids: list[str]
    version: int
    department_ids: list[str] = Field(default_factory=list)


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
    parent_id: str = "0"
    parent_outside_scope: bool = False


def role_key(value: int) -> int | str:
    # 历史角色主键可能超出浏览器安全整数范围
    return str(value) if value > 2**53 - 1 else value


class RoleRecord(BaseModel):
    id: int | str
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
    target_name: str = ""


def require_permission(account: Account, permission: str) -> None:
    require_capability(account, permission)


def user_scope(account: Account):
    company = (platform_user.c.tenant_id == 0) & (platform_user.c.is_deleted == 0)
    if 4 in account.role_ids:
        return company
    own = sa.or_(platform_user.c.id == account.id,platform_user.c.id.in_(account.management_user_ids),
        platform_user.c.department_id.in_(account.management_department_ids))
    if 2 in account.role_ids and account.managed_department_ids:
        own = sa.or_(own, platform_user.c.department_id.in_(account.managed_department_ids))
    return company & own


async def lock_target(session: AsyncSession, account: Account, user_id: int, version: int):
    await lock_admin(session, account)
    row = (await session.execute(sa.select(platform_user).where(
        platform_user.c.id == user_id, user_scope(account),
    ).with_for_update())).mappings().one_or_none()
    if row is None:
        raise AppError(404, "user_not_found", "员工不存在")
    if row["lock_version"] != version:
        raise AppError(409, "user_changed", "员工资料已变更，请刷新后再操作")
    return row


async def revoke_sessions(session: AsyncSession, account: Account, user_id: int) -> None:
    await session.execute(platform_user.update().where(
        platform_user.c.id == user_id, platform_user.c.tenant_id == 0, platform_user.c.is_deleted == 0,
    ).values(session_version=platform_user.c.session_version + 1,
             **modification(account)))


@router.get("/users", summary="按本人、明确管理部门或公司范围分页读取员工，不返回密码凭据")
async def list_users(
    account: CurrentAccount, session: Database,
    page: Annotated[int, Query(ge=1, le=100000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 10,
    username_prefix: Annotated[str, Query(max_length=64)] = "",
    department_id: Annotated[int | None, Query(ge=0, le=2**63 - 1)] = None,
) -> UserPage:
    require_permission(account, "user:read")
    condition = user_scope(account)
    if username_prefix:
        condition &= platform_user.c.username.startswith(username_prefix.lower(), autoescape=True)
    if department_id is not None:
        if department_id == 0:
            condition &= platform_user.c.department_id == 0
        else:
            children: dict[int, list[int]] = {}
            for dept_id, parent_id in (await session.execute(sa.select(
                auth_department.c.id, auth_department.c.parent_id).where(
                    auth_department.c.tenant_id == 0, auth_department.c.is_deleted == 0))).all():
                children.setdefault(parent_id, []).append(dept_id)
            selected = set()
            pending = [department_id]
            while pending:
                current = pending.pop()
                if current not in selected:
                    selected.add(current)
                    pending.extend(children.get(current, []))
            condition &= sa.or_(platform_user.c.department_id.in_(selected), sa.exists(
                sa.select(1).where(auth_user_department.c.user_id == platform_user.c.id,
                    auth_user_department.c.tenant_id == 0, auth_user_department.c.is_deleted == 0,
                    auth_user_department.c.department_id.in_(selected))))
    total = await session.scalar(sa.select(sa.func.count()).select_from(platform_user).where(condition))
    rows = (await session.execute(sa.select(platform_user.c.id, platform_user.c.username, platform_user.c.display_name,
        platform_user.c.department_id, platform_user.c.status, platform_user.c.lock_version)
        .where(condition).order_by(platform_user.c.username, platform_user.c.id)
        .offset((page - 1) * page_size).limit(page_size))).mappings().all()
    ids = [row["id"] for row in rows]
    roles: dict[int, list[int]] = {value: [] for value in ids}
    managed: dict[int, list[str]] = {value: [] for value in ids}
    departments: dict[int, list[str]] = {
        row["id"]: [str(row["department_id"])] if row["department_id"] else [] for row in rows
    }
    if ids:
        for user_id, dept_id in (await session.execute(sa.select(
            auth_user_department.c.user_id, auth_user_department.c.department_id).where(
                auth_user_department.c.user_id.in_(ids), auth_user_department.c.tenant_id == 0,
                auth_user_department.c.is_deleted == 0).order_by(auth_user_department.c.department_id))).all():
            if str(dept_id) not in departments[user_id]:
                departments[user_id].append(str(dept_id))
        for user_id, role_id in (await session.execute(sa.select(auth_user_role.c.user_id, auth_user_role.c.role_id)
            .join(auth_role,auth_role.c.id==auth_user_role.c.role_id)
            .where(auth_user_role.c.user_id.in_(ids), auth_user_role.c.tenant_id == 0,
                   auth_user_role.c.is_deleted == 0,auth_user_role.c.valid_until>datetime.now(UTC).replace(tzinfo=None),
                   auth_role.c.tenant_id==0,auth_role.c.is_deleted==0,auth_role.c.status==1,
                   sa.or_(auth_user_role.c.delegation_id==0,auth_user_role.c.delegation_id.in_(
                       sa.select(delegation.c.id).where(delegation.c.tenant_id==0,delegation.c.is_deleted==0,
                           delegation.c.status==1,delegation.c.valid_until>datetime.now(UTC).replace(tzinfo=None))))).order_by(auth_user_role.c.role_id))).all():
            if role_id not in roles[user_id]:roles[user_id].append(role_id)
        for user_id, dept_id in (await session.execute(sa.select(
            auth_managed_department.c.user_id, auth_managed_department.c.department_id).where(
            auth_managed_department.c.user_id.in_(ids), auth_managed_department.c.tenant_id == 0,
            auth_managed_department.c.is_deleted == 0).order_by(auth_managed_department.c.department_id))).all():
            if account.admin or account.id == user_id:
                managed[user_id].append(str(dept_id))
    return UserPage(items=[UserRecord(
        id=str(row["id"]), username=row["username"], display_name=row["display_name"],
        department_id=str(row["department_id"]), status=row["status"], role_ids=[role_key(value) for value in roles[row["id"]]],
        managed_department_ids=managed[row["id"]], version=row["lock_version"],
        department_ids=departments[row["id"]],
    ) for row in rows], total=total or 0, page=page, page_size=page_size)


@router.put("/users/{user_id}/roles", summary="分配已启用角色与明确部门范围；撤销旧会话", status_code=204)
async def assign_roles(user_id: PathId, body: RoleAssignment, account: CurrentAccount, session: Database) -> None:
    require_permission(account, "role:assign")
    await lock_target(session, account, user_id, body.version)
    if not account.admin or user_id == account.id or 4 in body.role_ids or await session.scalar(
            sa.select(auth_user_role.c.id).where(auth_user_role.c.user_id == user_id,
                auth_user_role.c.role_id == 4, auth_user_role.c.is_deleted == 0)):
        raise AppError(403, "protected_role", "仅超级管理员可为普通用户分配普通角色")
    for table, target, field, ids in [(auth_user_role, auth_role, "role_id", body.role_ids),
            (auth_managed_department, auth_department, "department_id", body.managed_department_ids)]:
        valid = await session.scalars(sa.select(target.c.id).where(target.c.id.in_(ids),
            target.c.status == 1, target.c.is_deleted == 0, target.c.tenant_id == 0))
        if set(valid) != set(map(int, ids)):
            raise AppError(422, "invalid_assignment", "角色或部门不可用")
        scope = (table.c.user_id == user_id) & (table.c.tenant_id == 0)
        if table is auth_user_role:
            await session.execute(table.update().where(scope).values(is_deleted=1, **modification(account)))
        else:
            await session.execute(table.delete().where(scope))
        for value in ids:
            stmt = insert(table).values(id=secrets.randbelow(2**63-1)+1, user_id=user_id,
                **{field:value}, create_user_id=account.id, create_user_name=account.username, **modification(account))
            if table is auth_user_role:
                stmt = stmt.on_duplicate_key_update(is_deleted=0,
                    delegation_id=0, **modification(account))
            await session.execute(stmt)
    await revoke_sessions(session, account, user_id)
    await session.execute(platform_user.update().where(platform_user.c.id == user_id).values(
        lock_version=platform_user.c.lock_version+1))
    await audit_change(session, account, "role:assign", user_id, body.model_dump())
    await session.commit()

@router.get("/departments", summary="按当前公司、本部门及明确管理范围读取部门")
async def list_departments(account: CurrentAccount, session: Database) -> list[DepartmentRecord]:
    require_permission(account, "department:read")
    condition = (auth_department.c.tenant_id == 0) & (auth_department.c.is_deleted == 0) & auth_department.c.id.in_(
        sa.select(feishu_department.c.department_id).where(feishu_department.c.tenant_id == 0, feishu_department.c.is_deleted == 0))
    if not account.admin:
        condition &= auth_department.c.id.in_({account.department_id, *account.managed_department_ids,*account.management_department_ids} - {0})
    rows = (await session.execute(sa.select(auth_department, feishu_department.c.parent_open_department_id)
        .join(feishu_department, (feishu_department.c.department_id == auth_department.c.id)
            & (feishu_department.c.tenant_id == 0) & (feishu_department.c.is_deleted == 0))
        .where(condition).order_by(auth_department.c.name, auth_department.c.id))).mappings().all()
    visible = {row["id"] for row in rows}
    return [DepartmentRecord(id=str(row["id"]), name=row["name"], status=row["status"], version=row["lock_version"],
        parent_id=str(row["parent_id"]) if row["parent_id"] in visible else "0",
        parent_outside_scope=(row["parent_id"] not in visible and row["parent_open_department_id"] not in {"", "0"}))
        for row in rows]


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
    return [RoleRecord(id=role_key(row["id"]), name=row["name"],
        permissions=sorted(permission for role_id, permission in permissions if role_id == row["id"]),
        data_scope=scopes.get(row["id"], "本人及角色授权资源")) for row in rows]


@router.get("/identity-audits", summary="分页读取公司身份管理审计，不返回密码或聊天正文")
async def list_audits(
    account: CurrentAccount, session: Database,
    page: Annotated[int, Query(ge=1, le=100000)] = 1,
    action: Annotated[str, Query(max_length=128)] = "",
    request_id: Annotated[str, Query(max_length=100)] = "",
    with_total: bool = False,
) -> list[AuditRecord] | dict:
    require_permission(account, "audit:read")
    conditions = [auth_audit.c.tenant_id == 0, auth_audit.c.is_deleted == 0]
    if action.strip():
        conditions.append(auth_audit.c.action == action.strip())
    if request_id.strip():
        conditions.append(auth_audit.c.request_id == request_id.strip())
    rows = (await session.execute(sa.select(auth_audit).where(*conditions).order_by(auth_audit.c.create_date.desc(), auth_audit.c.id.desc()).offset((page - 1) * 10).limit(10))).mappings().all()
    actor_ids = {row["create_user_id"] for row in rows}
    actors = (await session.execute(sa.select(platform_user.c.id, platform_user.c.display_name).where(
        platform_user.c.tenant_id == 0, platform_user.c.id.in_(actor_ids)))).all() if actor_ids else []
    actor_names = dict(actors)
    target_names = {}
    for actions, table, column in (
        (("user:", "auth:password:", "feishu:login", "feishu:provision"), platform_user, platform_user.c.display_name),
        (("department:",), auth_department, auth_department.c.name),
        (("system:resource:",), operation_resource, operation_resource.c.name),
        (("system:role:",), auth_role, auth_role.c.name),
        (("system:menu:",), system_menu, system_menu.c.name),
        (("system:dictionary:save",), dict_type, dict_type.c.name),
        (("system:dictionary:item:",), dict_item, dict_item.c.label),
    ):
        ids = {row["target_id"] for row in rows if row["action"].startswith(actions)}
        if ids:
            names = dict((await session.execute(sa.select(table.c.id, column).where(
                table.c.tenant_id == 0, table.c.id.in_(ids)))).all())
            target_names.update({row["id"]: names.get(row["target_id"], "") for row in rows
                                 if row["action"].startswith(actions)})
    items = [AuditRecord(
        id=str(row["id"]), action=row["action"], target_id=str(row["target_id"]),
        actor_id=str(row["create_user_id"]), actor_name=actor_names.get(row["create_user_id"]) or row["create_user_name"],
        target_name=("飞书组织架构" if row["action"] == "feishu:directory:sync" else
                     target_names.get(row["id"]) or (row["details"] or {}).get("name") or
                     (row["details"] or {}).get("label") or "历史对象名称不可用"),
        created_at=row["create_date"].isoformat() + "Z", request_id=row["request_id"], details=row["details"],
    ) for row in rows]
    if not with_total:
        return items
    total = await session.scalar(sa.select(sa.func.count()).select_from(auth_audit).where(*conditions))
    return dict(items=items, total=total, page=page, page_size=10)
