"""从启用角色加载动作权限，数据范围保留内置边界，管理员不隐式获得模型授权"""

from __future__ import annotations

import secrets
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


async def load_access(session: AsyncSession, user_id: int) -> RoleAccess:
    roles = list((await session.scalars(sa.select(auth_user_role.c.role_id).join(
        auth_role, auth_role.c.id == auth_user_role.c.role_id).where(
        auth_role.c.tenant_id == 0, auth_role.c.is_deleted == 0, auth_role.c.status == 1,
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
        permissions=sorted(set((await session.scalars(sa.select(role_permission.c.permission).where(
            role_permission.c.tenant_id == 0, role_permission.c.is_deleted == 0,
            role_permission.c.role_id.in_(roles),
        ))).all())),
    )


async def lock_admin(session: AsyncSession, account: Account) -> None:
    """身份管理串行复核当前管理员，防止并发互相撤权后仍使用旧身份写入"""
    await session.execute(sa.select(auth_role.c.id).where(auth_role.c.id == 4).with_for_update())
    current = (await session.execute(sa.select(platform_user.c.status, platform_user.c.session_version,
        sa.func.coalesce(feishu_identity.c.status, local_credential.c.status, 0).label("credential_status"))
        .select_from(platform_user.outerjoin(feishu_identity,
            (platform_user.c.id == feishu_identity.c.user_id) & (feishu_identity.c.tenant_id == 0) & (feishu_identity.c.is_deleted == 0))
            .outerjoin(local_credential,
                (platform_user.c.id == local_credential.c.user_id) & (local_credential.c.tenant_id == 0) & (local_credential.c.is_deleted == 0)))
        .where(platform_user.c.id == account.id, platform_user.c.tenant_id == 0, platform_user.c.is_deleted == 0).with_for_update())).mappings().one_or_none()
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
