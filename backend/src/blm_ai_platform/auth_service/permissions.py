"""内置角色的当前动作与数据范围，资源授权和聊天正文读取不由管理员身份隐式授予"""

from __future__ import annotations

import secrets
from typing import TYPE_CHECKING

import sqlalchemy as sa
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from blm_ai_platform.auth_service.models import (
    auth_audit, auth_department, auth_managed_department, auth_role, auth_user_role, local_credential, platform_user,
)
from blm_ai_platform.shared.context import request_context
from blm_ai_platform.shared.errors import AppError

if TYPE_CHECKING:
    from blm_ai_platform.auth_service.routes import Account


ROLE_NAMES = {1: "员工", 2: "部门负责人", 3: "AI资源管理员", 4: "平台管理员", 5: "审计员"}
ROLE_PERMISSIONS = {
    1: {"user:read", "department:read"},
    2: {"user:read", "department:read"},
    3: {"user:read", "department:read"},
    4: {"user:read", "user:manage", "department:read", "department:manage", "role:assign", "model:manage", "audit:read"},
    5: {"user:read", "department:read", "audit:read"},
}


class RoleAccess(BaseModel):
    role_ids: list[int]
    permissions: list[str]
    managed_department_ids: list[int]


async def load_access(session: AsyncSession, user_id: int) -> RoleAccess:
    roles = list((await session.scalars(sa.select(auth_user_role.c.role_id).where(
        auth_user_role.c.user_id == user_id, auth_user_role.c.tenant_id == 0, auth_user_role.c.is_deleted == 0,
    ))).all())
    departments = list((await session.scalars(sa.select(auth_managed_department.c.department_id)
        .select_from(auth_managed_department.join(auth_department,
                     auth_managed_department.c.department_id == auth_department.c.id))
        .where(auth_managed_department.c.user_id == user_id, auth_managed_department.c.tenant_id == 0,
               auth_managed_department.c.is_deleted == 0, auth_department.c.tenant_id == 0,
               auth_department.c.is_deleted == 0, auth_department.c.status == 1))).all()) if 2 in roles else []
    return RoleAccess(
        role_ids=sorted(roles), managed_department_ids=sorted(departments),
        permissions=sorted(set().union(*(ROLE_PERMISSIONS.get(role, set()) for role in roles))),
    )


async def lock_admin(session: AsyncSession, account: Account) -> None:
    """身份管理串行复核当前管理员，防止并发互相撤权后仍使用旧身份写入"""
    await session.execute(sa.select(auth_role.c.id).where(auth_role.c.id == 4).with_for_update())
    current = (await session.execute(sa.select(platform_user.c.status, local_credential.c.session_version,
        local_credential.c.status.label("credential_status"))
        .select_from(platform_user.join(local_credential, platform_user.c.id == local_credential.c.user_id))
        .where(platform_user.c.id == account.id, platform_user.c.tenant_id == 0, platform_user.c.is_deleted == 0,
               local_credential.c.tenant_id == 0, local_credential.c.is_deleted == 0).with_for_update())).mappings().one_or_none()
    role = await session.scalar(sa.select(auth_user_role.c.id).where(
        auth_user_role.c.user_id == account.id, auth_user_role.c.role_id == 4,
        auth_user_role.c.tenant_id == 0, auth_user_role.c.is_deleted == 0,
    ).with_for_update())
    if (current is None or current["status"] != 1 or current["credential_status"] != 1
            or current["session_version"] != account.session_version or role is None):
        raise AppError(403, "administrator_changed", "管理员身份已变更，请重新登录")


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
