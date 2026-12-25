"""从启用角色加载动作权限，数据范围保留内置边界，管理员不隐式获得模型授权"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime
from blm_ai_platform.auth_service.governance_models import user_permission, resource_access, delegation, log_scope, resource
from blm_ai_platform.shared.authorization import matches
from typing import TYPE_CHECKING

import sqlalchemy as sa
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from blm_ai_platform.auth_service.models import (
    auth_audit, auth_department, auth_managed_department, auth_role, auth_user_role, feishu_identity, local_credential, platform_user,
)
from blm_ai_platform.auth_service.system_models import role_permission
from blm_ai_platform.shared.context import request_context
from blm_ai_platform.shared.errors import AppError

if TYPE_CHECKING:
    from blm_ai_platform.auth_service.routes import Account


class RoleAccess(BaseModel):
    role_ids: list[int]
    permissions: list[str]
    managed_department_ids: list[int]
    management_user_ids: list[int] = []
    management_department_ids: list[int] = []
    resource_access: list[dict] = []
    log_access: list[dict] = []
    permission_sources: list[dict] = []


async def load_access(session: AsyncSession, user_id: int) -> RoleAccess:
    now = datetime.now(UTC).replace(tzinfo=None)
    valid_delegations = sa.select(delegation.c.id).where(delegation.c.status == 1, delegation.c.is_deleted == 0,
        delegation.c.tenant_id == 0, delegation.c.valid_until > now)
    roles = list((await session.scalars(sa.select(auth_user_role.c.role_id).join(
        auth_role, auth_role.c.id == auth_user_role.c.role_id).where(
        auth_role.c.tenant_id == 0, auth_role.c.is_deleted == 0, auth_role.c.status == 1,
        auth_user_role.c.user_id == user_id, auth_user_role.c.tenant_id == 0, auth_user_role.c.is_deleted == 0,
        auth_user_role.c.valid_until > now, sa.or_(auth_user_role.c.delegation_id == 0, auth_user_role.c.delegation_id.in_(valid_delegations)),
    ))).all())
    departments = list((await session.scalars(sa.select(auth_managed_department.c.department_id)
        .select_from(auth_managed_department.join(auth_department,
                     auth_managed_department.c.department_id == auth_department.c.id))
        .where(auth_managed_department.c.user_id == user_id, auth_managed_department.c.tenant_id == 0,
               auth_managed_department.c.is_deleted == 0, auth_department.c.tenant_id == 0,
               auth_department.c.is_deleted == 0, auth_department.c.status == 1))).all()) if 2 in roles else []
    roles=sorted(set(roles))
    now = datetime.now(UTC).replace(tzinfo=None)
    def live(table):
        return sa.and_(table.c.tenant_id == 0, table.c.is_deleted == 0,
            table.c.status == 1, table.c.valid_until > now)
    direct = (await session.execute(sa.select(user_permission).where(live(user_permission),
        user_permission.c.user_id == user_id))).mappings().all()
    active_delegations = set((await session.scalars(sa.select(delegation.c.id).where(live(delegation)))).all())
    direct = [row for row in direct if not row["delegation_id"] or row["delegation_id"] in active_delegations]
    scopes = (await session.execute(sa.select(resource_access).where(live(resource_access), sa.exists(sa.select(resource.c.id).where(
        resource.c.tenant_id == 0, resource.c.is_deleted == 0, sa.or_(resource.c.status == 1,
        resource_access.c.action.in_(["view","edit","view_metadata","edit_connection","manage_access"])),
        resource.c.resource_type == resource_access.c.resource_type, resource.c.resource_id == resource_access.c.resource_id,
        resource.c.environment == resource_access.c.environment)), sa.or_(
        (resource_access.c.subject_type == 1) & (resource_access.c.subject_id == user_id),
        (resource_access.c.subject_type == 2) & resource_access.c.subject_id.in_(roles))))).mappings().all()
    logs = (await session.execute(sa.select(log_scope).where(live(log_scope), sa.or_(
        (log_scope.c.subject_type == 1) & (log_scope.c.subject_id == user_id),
        (log_scope.c.subject_type == 2) & log_scope.c.subject_id.in_(roles))))).mappings().all()
    role_grants = sorted(set((await session.scalars(sa.select(role_permission.c.permission).where(
        role_permission.c.tenant_id == 0, role_permission.c.is_deleted == 0,
        role_permission.c.role_id.in_(roles)))).all()))
    boundaries=(await session.execute(sa.select(delegation).where(live(delegation),delegation.c.admin_user_id==user_id))).mappings().all()
    management_departments=sorted({int(v) for b in boundaries for v in (b["departments"] or []) if str(v).isdigit()})
    management_users={int(v) for b in boundaries for v in (b["subjects"] or []) if str(v).isdigit()}
    if management_departments:
        management_users.update((await session.scalars(sa.select(platform_user.c.id).where(platform_user.c.tenant_id==0,
            platform_user.c.is_deleted==0,platform_user.c.department_id.in_(management_departments)))).all())
    return RoleAccess(
        management_user_ids=sorted(management_users),
        management_department_ids=management_departments,
        resource_access=[dict(resource_type=row["resource_type"], resource_id=str(row["resource_id"]),
            environment=row["environment"], action=row["action"], source_id=str(row["id"])) for row in scopes
            if not row["delegation_id"] or row["delegation_id"] in active_delegations],
        log_access=[dict(data_kind=row["data_kind"], departments=row["departments"] or [],
            users=row["users"] or []) for row in logs],
        permission_sources=[dict(permission=row["permission"], source="personal", id=str(row["id"]),
            valid_until=row["valid_until"].isoformat()+"Z") for row in direct]
            + [dict(permission=code, source="role") for code in role_grants],
        role_ids=sorted(roles), managed_department_ids=sorted(departments),
        permissions=sorted(set(role_grants) | {row["permission"] for row in direct}),
    )


async def lock_admin(session: AsyncSession, account: Account) -> None:
    """身份管理串行复核当前管理员，防止并发互相撤权后仍使用旧身份写入"""
    await session.rollback()
    await session.execute(sa.select(auth_role.c.id).where(auth_role.c.id == 4).with_for_update())
    current = (await session.execute(sa.select(platform_user.c.status, platform_user.c.session_version,
        sa.func.coalesce(feishu_identity.c.status, local_credential.c.status, 0).label("credential_status"))
        .select_from(platform_user.outerjoin(feishu_identity,
            (platform_user.c.id == feishu_identity.c.user_id) & (feishu_identity.c.tenant_id == 0) & (feishu_identity.c.is_deleted == 0))
            .outerjoin(local_credential,
                (platform_user.c.id == local_credential.c.user_id) & (local_credential.c.tenant_id == 0) & (local_credential.c.is_deleted == 0)))
        .where(platform_user.c.id == account.id, platform_user.c.tenant_id == 0, platform_user.c.is_deleted == 0).with_for_update())).mappings().one_or_none()
    access = await load_access(session, account.id)
    if (current is None or current["status"] != 1 or current["credential_status"] != 1
            or current["session_version"] != account.session_version
            or any(not matches(access.permissions, code) for code in account.permissions)):
        raise AppError(403, "administrator_changed", "账号或操作权限已变化，请重新登录")
    for field,value in access.model_dump().items():setattr(account,field,value)
    account.admin=4 in access.role_ids



def modification(account: Account) -> dict:
    return {
        "modify_user_id": account.id, "modify_user_name": account.username,
        "modify_date": sa.func.utc_timestamp(),
    }


async def audit_change(session: AsyncSession, account: Account, action: str, target_id: int, details: dict) -> None:
    context = request_context.get()
    await session.execute(auth_audit.insert().values(
        id=secrets.randbelow(2**63 - 1) + 1, action=action, target_id=target_id,
        request_id=context.request_id if context else "", details=details,
        create_user_id=account.id, create_user_name=account.username,
        modify_user_id=account.id, modify_user_name=account.username,
    ))
