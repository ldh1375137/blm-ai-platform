"""飞书登录和全量同步共用员工部门关系，主部门仍用于预算和权限"""

import secrets

import sqlalchemy as sa

from blm_ai_platform.auth_service.models import auth_user_department


async def synchronize_departments(session, user_id: int, department_ids: list[int]) -> bool:
    """在调用方事务和身份管理锁内替换完整关系，返回是否发生变化"""
    desired = set(department_ids) - {0}
    condition = (auth_user_department.c.user_id == user_id) & (auth_user_department.c.tenant_id == 0)
    current = set((await session.scalars(sa.select(auth_user_department.c.department_id).where(
        condition, auth_user_department.c.is_deleted == 0))).all())
    if current == desired:
        return False
    await session.execute(auth_user_department.delete().where(condition))
    if desired:
        await session.execute(auth_user_department.insert(), [
            dict(id=secrets.randbelow(2**63 - 1) + 1, user_id=user_id, department_id=value)
            for value in sorted(desired)
        ])
    return True
