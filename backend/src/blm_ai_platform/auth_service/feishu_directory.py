"""管理员手动同步飞书授权范围内的组织快照，读取完成后再原子写入"""

import asyncio
import re
import secrets

import httpx
import sqlalchemy as sa
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, ValidationError

from blm_ai_platform.auth_service.feishu import EmployeeProfile, configured, feishu_request
from blm_ai_platform.auth_service.department_membership import synchronize_departments
from blm_ai_platform.auth_service.models import (
    auth_department, auth_user_role, feishu_department, feishu_identity, platform_user,
)
from blm_ai_platform.auth_service.permissions import audit_change, lock_admin, modification
from blm_ai_platform.auth_service.routes import CurrentAccount, Database
from blm_ai_platform.shared.browser_auth import protect_browser_request
from blm_ai_platform.shared.errors import AppError


router = APIRouter(prefix="/api/v1/auth/feishu", tags=["feishu-directory"],
                   dependencies=[Depends(protect_browser_request)])


class DepartmentStatus(BaseModel):
    is_deleted: bool = Field(strict=True)


class DirectoryDepartment(BaseModel):
    open_department_id: str = Field(max_length=80, pattern=r"^od-[A-Za-z0-9_-]+$")
    parent_department_id: str = Field(max_length=80, pattern=r"^(0|od-[A-Za-z0-9_-]+)$")
    name: str = Field(min_length=1, max_length=100, pattern=r"\S")
    status: DepartmentStatus


class DirectoryScope(BaseModel):
    department_ids: list[str] = Field(default_factory=list)
    user_ids: list[str] = Field(default_factory=list)
    group_ids: list[str] = Field(default_factory=list)


class DirectorySnapshot(BaseModel):
    departments: dict[str, DirectoryDepartment]
    users: dict[str, EmployeeProfile]


class SyncResult(BaseModel):
    departments: int = 0
    users: int = 0
    created_users: int = 0
    updated_users: int = 0
    disabled_users: int = 0
    skipped_users: int = 0
    missing_users: int = 0
    missing_departments: int = 0
    outside_parent_departments: int = 0


async def directory_pages(client, path, headers, **params):
    """逐页读取，不将失败页或重复游标当作完整快照"""
    tokens = set()
    while True:
        response = await feishu_request(client, "GET", path, headers=headers, params={"page_size": 50, **params})
        data = response.get("data")
        if not isinstance(data, dict) or not isinstance(data.get("has_more"), bool):
            raise AppError(502, "invalid_feishu_directory", "飞书通讯录分页信息不完整，本次未同步")
        yield data
        if not data["has_more"]:
            return
        token = data.get("page_token")
        if not isinstance(token, str) or not token or token in tokens:
            raise AppError(502, "invalid_feishu_directory", "飞书通讯录分页游标异常，本次未同步")
        tokens.add(token)
        params["page_token"] = token


async def fetch_directory(settings) -> DirectorySnapshot:
    """只读已授权通讯录，部门与人员全部校验完成后交由调用方写入"""
    departments = {}
    users = {}
    ids = {"department_id_type": "open_department_id", "user_id_type": "open_id"}
    async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
        tenant = await feishu_request(client, "POST", "auth/v3/tenant_access_token/internal", json={
            "app_id": settings.feishu_app_id, "app_secret": settings.feishu_app_secret.get_secret_value(),
        })
        token = tenant.get("tenant_access_token")
        if not isinstance(token, str) or not token:
            raise AppError(502, "invalid_feishu_identity", "飞书未返回有效应用凭据")
        headers = {"Authorization": "Bearer " + token}
        department_ids = set()
        user_ids = set()
        async for data in directory_pages(client, "contact/v3/scopes", headers, **ids):
            scope = DirectoryScope.model_validate(data)
            if scope.group_ids:
                raise AppError(422, "feishu_group_scope_unsupported",
                    "当前同步支持按部门及员工授权，请将通讯录可访问范围配置为部门或员工后重试")
            department_ids.update(scope.department_ids)
            user_ids.update(scope.user_ids)
        # 授权部门不一定从企业根节点开始，只遍历范围内的子树
        pending = sorted(department_ids)
        visited = set()
        while pending:
            external_id = pending.pop()
            if external_id in visited:
                continue
            if external_id != "0" and not re.fullmatch(r"od-[A-Za-z0-9_-]{1,77}", external_id):
                raise ValueError("invalid_department_id")
            visited.add(external_id)
            if len(visited) > 10000:
                raise AppError(422, "feishu_directory_too_large", "部门数量超过单次同步上限10000，本次未同步")
            if external_id != "0":
                detail = await feishu_request(client, "GET", "contact/v3/departments/" + external_id,
                    headers=headers, params=ids)
                raw = detail.get("data", {}).get("department", {})
                if "parent_department_id" not in raw:
                    raise AppError(502, "feishu_department_permission_denied",
                        "缺少部门层级字段，请开通contact:department.organize:readonly并发布生效")
                department = DirectoryDepartment.model_validate(raw)
                if department.open_department_id != external_id:
                    raise ValueError("department_id_mismatch")
                departments[external_id] = department
                if department.status.is_deleted:
                    continue
            async for data in directory_pages(client, "contact/v3/departments/" + external_id + "/children",
                    headers, **ids, fetch_child="false"):
                items = data.get("items", [])
                if not isinstance(items, list):
                    raise ValueError("invalid_department_items")
                for item in items:
                    child = DirectoryDepartment.model_validate(item)
                    if child.parent_department_id != external_id:
                        raise ValueError("department_parent_mismatch")
                    pending.append(child.open_department_id)
            async for data in directory_pages(client, "contact/v3/users/find_by_department", headers,
                    **ids, department_id=external_id):
                items = data.get("items", [])
                if not isinstance(items, list):
                    raise ValueError("invalid_user_items")
                for item in items:
                    user = EmployeeProfile.model_validate(item)
                    users[user.open_id] = user
        for user_id in sorted(user_ids - users.keys()):
            if not re.fullmatch(r"ou_[A-Za-z0-9_-]{1,77}", user_id):
                raise ValueError("invalid_user_id")
            data = await feishu_request(client, "GET", "contact/v3/users/" + user_id, headers=headers, params=ids)
            user = EmployeeProfile.model_validate(data.get("data", {}).get("user"))
            if user.open_id != user_id:
                raise ValueError("user_id_mismatch")
            users[user_id] = user
        if len(users) > 100000:
            raise AppError(422, "feishu_directory_too_large", "员工数量超过单次同步上限100000，本次未同步")
        # 员工可被单独授权，其部门不一定在授权子树中；仍需明确读取，不能悄悄清空归属
        required_departments = {value for user in users.values()
            if not (user.status.is_frozen or user.status.is_resigned or user.status.is_exited)
            for value in user.department_ids}
        for external_id in sorted(required_departments - departments.keys() - {"0"}):
            if not re.fullmatch(r"od-[A-Za-z0-9_-]{1,77}", external_id):
                raise ValueError("invalid_department_id")
            data = await feishu_request(client, "GET", "contact/v3/departments/" + external_id,
                headers=headers, params=ids)
            raw = data.get("data", {}).get("department", {})
            if "parent_department_id" not in raw:
                raise AppError(502, "feishu_department_permission_denied",
                    "缺少部门层级字段，请开通contact:department.organize:readonly并发布生效")
            department = DirectoryDepartment.model_validate(raw)
            if department.open_department_id != external_id:
                raise ValueError("department_id_mismatch")
            departments[external_id] = department
    for external_id in departments:
        ancestors = {external_id}
        parent = departments[external_id].parent_department_id
        while parent in departments:
            if parent in ancestors:
                raise ValueError("cyclic_departments")
            ancestors.add(parent)
            parent = departments[parent].parent_department_id
    return DirectorySnapshot(departments=departments, users=users)


async def apply_directory(session, settings, actor, snapshot: DirectorySnapshot) -> SyncResult:
    """与登录、角色分配采用同一管理员边界锁，整批提交或回滚，不按缺失停用"""
    await lock_admin(session, actor)
    result = SyncResult(departments=len(snapshot.departments), users=len(snapshot.users))
    old_departments = {row["open_department_id"]: row for row in (await session.execute(
        sa.select(feishu_department).where(feishu_department.c.tenant_key == settings.feishu_tenant_key,
            feishu_department.c.tenant_id == 0, feishu_department.c.is_deleted == 0))).mappings()}
    local_ids = {key: row["department_id"] for key, row in old_departments.items()}
    for external_id, department in snapshot.departments.items():
        if external_id not in local_ids:
            local_ids[external_id] = secrets.randbelow(2**63 - 1) + 1
            await session.execute(auth_department.insert().values(id=local_ids[external_id], name=department.name))
            await session.execute(feishu_department.insert().values(id=secrets.randbelow(2**63 - 1) + 1,
                department_id=local_ids[external_id], tenant_key=settings.feishu_tenant_key,
                open_department_id=external_id))
    for external_id, department in snapshot.departments.items():
        parent_id = local_ids.get(department.parent_department_id, 0) if department.parent_department_id in snapshot.departments else 0
        if department.parent_department_id != "0" and not parent_id:
            result.outside_parent_departments += 1
        await session.execute(auth_department.update().where(auth_department.c.id == local_ids[external_id]).values(
            name=department.name, status=int(not department.status.is_deleted), parent_id=parent_id,
            lock_version=auth_department.c.lock_version + 1, **modification(actor)))
        await session.execute(feishu_department.update().where(
            feishu_department.c.department_id == local_ids[external_id]).values(
                parent_open_department_id=department.parent_department_id, **modification(actor)))
    result.missing_departments = len(old_departments.keys() - snapshot.departments.keys())
    bindings = {row["open_id"]: row for row in (await session.execute(sa.select(feishu_identity).where(
        feishu_identity.c.app_id == settings.feishu_app_id, feishu_identity.c.tenant_key == settings.feishu_tenant_key,
        feishu_identity.c.tenant_id == 0).with_for_update())).mappings()}
    people = {row["id"]: row for row in (await session.execute(sa.select(platform_user).where(
        platform_user.c.id.in_([row["user_id"] for row in bindings.values()]),
        platform_user.c.tenant_id == 0).with_for_update())).mappings()} if bindings else {}
    result.missing_users = len({key for key, row in bindings.items() if not row["is_deleted"]} - snapshot.users.keys())
    for external_id, profile in snapshot.users.items():
        binding = bindings.get(external_id)
        row = people.get(binding["user_id"]) if binding else None
        if binding and (binding["is_deleted"] or binding["status"] != 1 or row is None or row["is_deleted"]):
            result.skipped_users += 1
            continue
        state = profile.status
        if state.is_frozen or state.is_resigned or state.is_exited:
            if row is not None and row["status"] != 0:
                await session.execute(platform_user.update().where(platform_user.c.id == row["id"]).values(
                    status=0, session_version=platform_user.c.session_version + 1,
                    lock_version=platform_user.c.lock_version + 1, **modification(actor)))
                result.disabled_users += 1
            else:
                result.skipped_users += 1
            continue
        status = 1 if state.is_activated else 2
        available = [local_ids[value] for value in profile.department_ids if value != "0"
                     and value in local_ids and (value not in snapshot.departments or not snapshot.departments[value].status.is_deleted)]
        department_id = available[0] if available else 0
        membership_changed = await synchronize_departments(session, row["id"], available) if row else False
        if binding is None:
            user_id = secrets.randbelow(2**63 - 1) + 1
            administrator = external_id == settings.feishu_bootstrap_admin_open_id
            await session.execute(platform_user.insert().values(id=user_id, username="fs_" + str(user_id),
                display_name=profile.name, status=status, department_id=department_id, admin=int(administrator)))
            await session.execute(feishu_identity.insert().values(id=secrets.randbelow(2**63 - 1) + 1,
                user_id=user_id, app_id=settings.feishu_app_id, tenant_key=settings.feishu_tenant_key, open_id=external_id))
            for role_id in ([1, 4] if administrator else [1]):
                await session.execute(auth_user_role.insert().values(id=secrets.randbelow(2**63 - 1) + 1,
                    user_id=user_id, role_id=role_id))
            await synchronize_departments(session, user_id, available)
            result.created_users += 1
        elif (row["display_name"] != profile.name or row["department_id"] != department_id
                or row["status"] != status or membership_changed):
            changes = dict(display_name=profile.name, department_id=department_id, status=status,
                lock_version=platform_user.c.lock_version + 1, **modification(actor))
            if row["department_id"] != department_id or row["status"] != status:
                changes["session_version"] = platform_user.c.session_version + 1
            await session.execute(platform_user.update().where(platform_user.c.id == row["id"]).values(**changes))
            result.updated_users += 1
    await audit_change(session, actor, "feishu:directory:sync", 0, result.model_dump())
    await session.commit()
    return result


@router.post("/directory/sync", summary="平台管理员手动同步飞书可见员工及部门，缺失不自动停用")
async def sync_directory(request: Request, account: CurrentAccount, session: Database) -> SyncResult:
    if 4 not in account.role_ids or "role:assign" not in account.permissions:
        raise AppError(403, "permission_denied", "仅平台管理员可以同步组织架构")
    settings = configured(request)
    # 外部读取期间不占用数据库事务；写入前重新锁定并复核管理员
    await session.rollback()
    try:
        async with asyncio.timeout(120):
            snapshot = await fetch_directory(settings)
        return await apply_directory(session, settings, account, snapshot)
    except TimeoutError:
        await session.rollback()
        raise AppError(504, "feishu_directory_timeout", "读取飞书组织架构超时，本次未同步，请稍后重试") from None
    except (ValidationError, ValueError):
        await session.rollback()
        raise AppError(502, "invalid_feishu_directory", "飞书组织数据或权限字段不完整，本次未同步") from None
