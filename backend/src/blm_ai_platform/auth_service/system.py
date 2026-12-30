"""用户复用身份模块，提供数据库角色、导航及字典管理，所有变更保留审计"""

import os
import platform
import secrets
import time
from pathlib import Path
from typing import Literal

from blm_ai_platform.auth_service import role_ai
import psutil
import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.exc import IntegrityError

from blm_ai_platform.auth_service.management import PathId, VersionInput, require_permission, role_key
from blm_ai_platform.auth_service.models import auth_role, auth_user_role, feishu_identity, local_credential, platform_user
from blm_ai_platform.auth_service.permissions import audit_change, lock_admin, modification
from blm_ai_platform.auth_service.routes import CurrentAccount, Database
from blm_ai_platform.auth_service.system_catalog import ADMIN_ONLY, ICONS, ROUTES, WELCOME_ENTRY_MENUS
from blm_ai_platform.auth_service.system_models import dict_item, dict_type, operation_resource, role_menu, role_permission, system_menu
from blm_ai_platform.shared.browser_auth import protect_browser_request
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.authorization import capable

router = APIRouter(prefix="/api/v1/system", tags=["system-management"], dependencies=[Depends(protect_browser_request)])


class NamedInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    name: str = Field(min_length=1, max_length=100)
    status: Literal[0, 1] = 1

    @field_validator("name")
    @classmethod
    def trim_name(cls, value):
        if not value.strip():
            raise ValueError("名称不能为空白")
        return value.strip()


class RoleInput(NamedInput, VersionInput):
    code: str = Field(min_length=3, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    remark: str = Field(default="", max_length=1000)
    permissions: list[str] = Field(default_factory=list, max_length=1000)
    ai_resources: list[str] = Field(default_factory=list)
    menu_ids: list[int] = Field(default_factory=list, max_length=500)


class MenuInput(NamedInput, VersionInput):
    parent_id: int = Field(default=0, ge=0, le=2**63-1)
    path: str = Field(default="", max_length=300)
    icon: str = Field(default="menu", max_length=30)
    kind: Literal[1, 2]
    sort_order: int = Field(default=0, ge=0, le=100000)
    visible: Literal[0, 1] = 1


class DictTypeInput(NamedInput, VersionInput):
    code: str = Field(min_length=3, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    remark: str = Field(default="", max_length=1000)


class DictItemInput(VersionInput):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    label: str = Field(min_length=1, max_length=100)
    value: int = Field(gt=0, le=2**31-1)
    sort_order: int = Field(default=0, ge=0, le=100000)
    status: Literal[0, 1] = 1
    remark: str = Field(default="", max_length=1000)

    @field_validator("label")
    @classmethod
    def trim_label(cls, value):
        if not value.strip():
            raise ValueError("字典项名称不能为空白")
        return value.strip()


def active(table):
    return (table.c.tenant_id == 0) & (table.c.is_deleted == 0)


def record(row):
    return {key: (str(value) if key in {"id", "parent_id", "type_id"} else value)
            for key, value in row.items() if key not in {
                "tenant_id", "create_user_id", "create_user_name", "modify_user_id", "modify_user_name",
                "delete_user_id", "delete_user_name", "delete_date", "is_deleted", "modify_time_stamp", "lock_version",
            }} | {"version": row["lock_version"]}


async def locked(session, table, object_id, version):
    row = (await session.execute(sa.select(table).where(active(table), table.c.id == object_id).with_for_update())).mappings().one_or_none()
    if row is None:
        raise AppError(404, "configuration_not_found", "配置不存在")
    if row["lock_version"] != version:
        raise AppError(409, "configuration_changed", "配置已变更，请刷新后再操作")
    return row


async def write_record(session, table, body, object_id, account, action, extra=None):
    values = body.model_dump(exclude={"version", "permissions", "menu_ids", "ai_resources"}) | (extra or {})
    if object_id is None:
        if body.version != 0:
            raise AppError(422, "invalid_version", "新增配置的版本必须为0")
        object_id = secrets.randbelow(2**31-1000)+1000 if table is auth_role else secrets.randbelow(2**63-1)+1
        statement = table.insert().values(id=object_id, **values, create_user_id=account.id,
            create_user_name=account.username, **modification(account))
    else:
        await locked(session, table, object_id, body.version)
        statement = table.update().where(table.c.id == object_id, active(table)).values(
            **values, lock_version=table.c.lock_version+1, **modification(account))
    try:
        await session.execute(statement)
    except IntegrityError:
        raise AppError(409, "configuration_conflict", "编码、名称或数字值已存在") from None
    details = values | ({"permissions": body.permissions, "menu_ids": body.menu_ids, "ai_resources": body.ai_resources} if isinstance(body, RoleInput) else {})
    await audit_change(session, account, action, object_id, details)
    return object_id


async def dict_writer(session, account):
    require_permission(account,"system:dict:manage")
    await lock_admin(session,account)


CORE_OPERATIONS = {"*", "role:assign", "user:read", "department:read", "system:role:manage",
                   "system:menu:manage", "system:resource:manage"}


class OperationInput(NamedInput, VersionInput):
    code: str = Field(max_length=100, pattern=r"^(\*|[a-z][a-z0-9_]*(?::[a-z][a-z0-9_]*)+)$")
    menu_id: int = Field(ge=0, le=2**63-1)
    remark: str = Field(default="", max_length=500)


async def operation_rows(session, keyword="", menu_id=None, status=None, page=None):
    table = operation_resource
    query = sa.select(table, system_menu.c.name.label("menu_name")).outerjoin(system_menu,
        sa.and_(system_menu.c.id == table.c.menu_id, active(system_menu))).where(active(table))
    if keyword.strip():
        query = query.where(sa.or_(table.c.code.contains(keyword.strip(), autoescape=True),
            table.c.name.contains(keyword.strip(), autoescape=True)))
    if menu_id is not None:
        query = query.where(table.c.menu_id == menu_id)
    if status is not None:
        query = query.where(table.c.status == status)
    if page:
        total = await session.scalar(sa.select(sa.func.count()).select_from(query.subquery()))
        query = query.offset((page-1)*10).limit(10)
    rows = (await session.execute(query.order_by(table.c.create_date.desc(), table.c.id.desc()))).mappings()
    items = [record(row) | {"menu_id":str(row["menu_id"]), "admin_only":row["code"] in ADMIN_ONLY,
        "protected":row["code"] in CORE_OPERATIONS} for row in rows]
    return {"items":items, "total":total} if page else items


@router.get("/resources", summary="分页查询操作资源")
async def resources(account: CurrentAccount, session: Database, page:int=Query(1,ge=1,le=100000),
                    keyword:str=Query("",max_length=100), menu_id:int | None=None, status:int | None=Query(None,ge=0,le=1)):
    require_permission(account, "system:resource:manage")
    data = await operation_rows(session, keyword, menu_id, status, page)
    menus = await session.execute(sa.select(system_menu.c.id, system_menu.c.name).where(
        active(system_menu), system_menu.c.kind == 2).order_by(system_menu.c.sort_order, system_menu.c.id))
    return data | {"menus":[{"id":str(key),"name":name} for key,name in menus]}


async def operation_writer(session, account):
    await lock_admin(session, account)
    if not account.admin:
        raise AppError(403, "resource_admin_required", "仅超级管理员可维护操作资源")


async def save_operation(session, account, body, object_id=None):
    await operation_writer(session, account)
    old = await locked(session, operation_resource, object_id, body.version) if object_id else None
    if old and old["code"] != body.code:
        raise AppError(422, "immutable_permission", "权限标识不能修改")
    if not old and (body.code == "*" or body.code.startswith("tool:")):
        raise AppError(422, "reserved_permission", "全局权限与工具调用标识为系统保留")
    if body.code in CORE_OPERATIONS and not body.status:
        raise AppError(409, "protected_operation", "核心权限不能停用")
    if body.menu_id or not old or old["menu_id"]:
        if not await session.scalar(sa.select(system_menu.c.id).where(active(system_menu),
                system_menu.c.kind == 2, system_menu.c.id == body.menu_id)):
            raise AppError(422, "invalid_menu", "请选择有效的页面菜单")
    key = await write_record(session, operation_resource, body, object_id, account, "system:resource:save")
    await session.commit()
    return {"id":str(key)}


@router.post("/resources", status_code=201, summary="新增操作资源")
async def create_operation(body:OperationInput, account:CurrentAccount, session:Database):
    return await save_operation(session, account, body)


@router.put("/resources/{object_id}", summary="编辑或启停操作资源")
async def update_operation(object_id:PathId, body:OperationInput, account:CurrentAccount, session:Database):
    return await save_operation(session, account, body, object_id)


@router.delete("/resources/{object_id}", status_code=204, summary="删除未分配的自定义操作资源")
async def delete_operation(object_id:PathId, version:int, account:CurrentAccount, session:Database):
    await operation_writer(session, account)
    old = await locked(session, operation_resource, object_id, version)
    if old["builtin"]:
        raise AppError(409, "builtin_resource", "内置资源不能删除")
    if await session.scalar(sa.select(role_permission.c.id).where(active(role_permission),
            role_permission.c.permission == old["code"])):
        raise AppError(409, "operation_in_use", "请先在角色管理中解除该资源的授权")
    await session.execute(operation_resource.update().where(operation_resource.c.id == object_id).values(
        is_deleted=1, delete_user_id=account.id, delete_user_name=account.username,
        delete_date=sa.func.utc_timestamp(), **modification(account)))
    await audit_change(session, account, "system:resource:delete", object_id, {"code":old["code"]})
    await session.commit()


@router.get("/catalog", summary="查询可配置的真实路由、图标和操作，不支持任意代码注入")
async def catalog(account: CurrentAccount, session: Database):
    if not capable(account,"system:menu:manage") and not capable(account,"system:role:manage"):
        raise AppError(403,"permission_denied","没有配置目录查看能力")
    permissions = await operation_rows(session)
    return {"ai_resources": await role_ai.options(session) if account.admin else [], "routes": ROUTES, "icons": ICONS,
            "permissions": permissions}


@router.get("/host-metrics", summary="读取认证服务所在部署节点的即时资源使用情况")
def host_metrics(account: CurrentAccount, response: Response):
    require_permission(account, ROUTES["/services"])
    response.headers["Cache-Control"] = "no-store"
    # 在 FastAPI 工作线程内采样，避免阻塞事件循环或首次读取时返回虚假的零值。
    try:
        cpu = psutil.cpu_percent(interval=0.25)
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage(Path.cwd().anchor)
        return dict(os=platform.system(), logical_cpus=os.cpu_count(), cpu_percent=cpu,
            uptime_seconds=max(0, int(time.time() - psutil.boot_time())),
            memory=dict(total=memory.total, available=memory.available, percent=memory.percent),
            disk=dict(total=disk.total, available=disk.free, percent=disk.percent))
    except (OSError, psutil.Error):
        raise AppError(503, "metrics_unavailable", "暂时无法采集服务器指标") from None


@router.get("/navigation", summary="读取当前账号启用角色可见的导航树，页面菜单不替代后端权限")
async def navigation(account: CurrentAccount, session: Database):
    rows = (await session.execute(sa.select(system_menu).where(active(system_menu), system_menu.c.status == 1,
        system_menu.c.visible == 1).order_by(system_menu.c.sort_order, system_menu.c.id))).mappings().all()
    granted = set((await session.scalars(sa.select(role_menu.c.menu_id).where(
        active(role_menu), role_menu.c.role_id.in_(account.role_ids)))).all())
    by_id = {row["id"]: row for row in rows}
    included = set()
    for row in rows:
        if row["path"] == "/team-usage" and not (account.admin or 2 in account.role_ids):
            continue
        if row["kind"] != 2 or (not account.admin and row["id"] not in granted and row["path"] != "/"):
            continue
        if row["path"] == "/skills/audits" and not capable(account, "log:metadata:read"):
            continue
        permission = ROUTES.get(row["path"])
        if permission is None or (permission and not capable(account, permission)):
            continue
        ancestors = [row["id"]]
        parent = row["parent_id"]
        while parent and parent in by_id and parent not in ancestors:
            ancestors.append(parent)
            parent = by_id[parent]["parent_id"]
        if parent == 0:
            included.update(ancestors)
    return [record(row) | {"welcome_entry": row["id"] in WELCOME_ENTRY_MENUS} for row in rows if row["id"] in included]


@router.get("/menus", summary="读取全部菜单配置")
async def menus(account: CurrentAccount, session: Database):
    if not capable(account,"system:menu:manage") and not capable(account,"system:role:manage"):
        raise AppError(403,"permission_denied","没有配置目录查看能力")
    rows = (await session.execute(sa.select(system_menu).where(active(system_menu)).order_by(system_menu.c.sort_order, system_menu.c.id))).mappings()
    return [record(row) for row in rows]


async def save_menu(body, account, session, object_id=None):
    require_permission(account, "system:menu:manage")
    await lock_admin(session, account)
    if body.icon not in ICONS or (body.kind == 1 and body.path) or (body.kind == 2 and body.path not in ROUTES):
        raise AppError(422, "invalid_menu", "请选择已实现路由和有效图标，目录不能配置页面路由")
    rows = (await session.execute(sa.select(system_menu).where(active(system_menu)).with_for_update())).mappings().all()
    by_id = {row["id"]: row for row in rows}
    parent = body.parent_id
    visited = {object_id} if object_id else set()
    depth = 0
    while parent:
        if parent in visited or parent not in by_id or by_id[parent]["kind"] != 1 or depth >= 8:
            raise AppError(422, "invalid_menu_parent", "上级必须是有效目录，不能循环或超过8级")
        visited.add(parent); parent = by_id[parent]["parent_id"]; depth += 1
    if any(row["id"] != object_id and row["kind"] == 2 and row["path"] == body.path for row in rows) and body.kind == 2:
        raise AppError(409, "duplicate_menu_path", "此路由已配置菜单，请编辑现有菜单")
    if object_id and body.kind == 2 and any(row["parent_id"] == object_id for row in rows):
        raise AppError(409, "menu_has_children", "有子菜单的目录不能改为页面")
    if object_id and body.kind == 1 and await session.scalar(sa.select(operation_resource.c.id).where(
            active(operation_resource), operation_resource.c.menu_id == object_id)):
        raise AppError(409, "menu_has_operations", "存在关联操作资源，不能改为目录")
    protected = {30, 101, 303, 304, 313}
    if object_id in protected:
        old = by_id.get(object_id)
        if old and (body.status != 1 or body.visible != 1 or body.parent_id != old["parent_id"] or body.kind != old["kind"] or body.path != old["path"]):
            raise AppError(409, "protected_menu", "欢迎页与角色、菜单管理入口及其目录不能隐藏、停用或更换路由")
    object_id = await write_record(session, system_menu, body, object_id, account, "system:menu:save")
    await session.commit()
    return {"id": str(object_id)}


@router.post("/menus", status_code=201, summary="创建菜单")
async def create_menu(body: MenuInput, account: CurrentAccount, session: Database):
    return await save_menu(body, account, session)


@router.put("/menus/{object_id}", summary="编辑菜单名称、层级、图标、顺序和可见性")
async def update_menu(object_id: PathId, body: MenuInput, account: CurrentAccount, session: Database):
    return await save_menu(body, account, session, object_id)


@router.get("/roles", summary="读取可配置角色及菜单、操作权限")
async def roles(account: CurrentAccount, session: Database):
    require_permission(account, "system:role:manage")
    rows = (await session.execute(sa.select(auth_role).where(active(auth_role)).order_by(auth_role.c.id))).mappings().all()
    grants = (await session.execute(sa.select(role_permission.c.role_id, role_permission.c.permission).where(active(role_permission)))).all()
    links = (await session.execute(sa.select(role_menu.c.role_id, role_menu.c.menu_id).where(active(role_menu)))).all()
    resources = (await session.execute(sa.select(role_ai.links))).all()
    return [record(row) | {"ai_resources": [f"{r.resource_type}:{r.resource_id}" for r in resources if r.role_id == row["id"]],
        "id": role_key(row["id"]), "builtin": row["id"] <= 5,
        "permissions": [permission for role_id, permission in grants if role_id == row["id"]],
        "menu_ids": [str(menu_id) for role_id, menu_id in links if role_id == row["id"]]} for row in rows]


async def save_role(body, account, session, object_id=None):
    require_permission(account, "system:role:manage")
    await lock_admin(session, account)
    if not account.admin or object_id == 4:
        raise AppError(403, "protected_role", "仅超级管理员可维护普通角色")
    known = set(await session.scalars(sa.select(operation_resource.c.code).where(active(operation_resource),
        operation_resource.c.status == 1)))
    if object_id:
        # 允许保留或回收已停用的关联，禁止新授予
        known.update(await session.scalars(sa.select(role_permission.c.permission).where(
            active(role_permission), role_permission.c.role_id == object_id)))
    if len(set(body.permissions)) != len(body.permissions) or set(body.permissions)-known:
        raise AppError(422, "invalid_permission", "权限码不存在或重复")
    if {"*", "role:assign"}.intersection(body.permissions):
        raise AppError(403, "root_permission_protected", "全局能力和角色分配仅限超级管理员")
    if object_id:
        old = await locked(session, auth_role, object_id, body.version)
        if body.code != old["code"]:
            raise AppError(422, "immutable_role_code", "角色编码不能修改")
        if object_id <= 5 and body.status != 1:
            raise AppError(409, "builtin_role", "内置角色不能停用")
    menu_ids = set(body.menu_ids)
    available = set((await session.scalars(sa.select(system_menu.c.id).where(active(system_menu), system_menu.c.id.in_(menu_ids)))).all())
    if menu_ids != available:
        raise AppError(422, "invalid_menu", "菜单不存在")
    if not menu_ids.intersection({101, 102}):
        raise AppError(422, "required_home", "须保留欢迎页菜单；其他角色也可沿用逻辑模型菜单")
    object_id = await write_record(session, auth_role, body, object_id, account, "system:role:save")
    for table, field, values in [(role_permission, "permission", body.permissions), (role_menu, "menu_id", list(menu_ids))]:
        await session.execute(table.update().where(table.c.role_id == object_id, table.c.tenant_id == 0).values(is_deleted=1, **modification(account)))
        for value in values:
            statement = insert(table).values(id=secrets.randbelow(2**63-1)+1, role_id=object_id, **{field:value},
                create_user_id=account.id, create_user_name=account.username, **modification(account))
            await session.execute(statement.on_duplicate_key_update(is_deleted=0, **modification(account)))
    await role_ai.save_links(session, object_id, body.ai_resources, account.id)
    affected = sa.select(auth_user_role.c.user_id).where(active(auth_user_role), auth_user_role.c.role_id == object_id)
    await session.execute(platform_user.update().where(active(platform_user), platform_user.c.id.in_(affected)).values(
        session_version=platform_user.c.session_version+1, lock_version=platform_user.c.lock_version+1, **modification(account)))
    await session.commit()
    return {"id": object_id}


@router.delete("/roles/{object_id}", status_code=204, summary="删除未分配的普通角色")
async def delete_role(object_id: PathId, version: int, account: CurrentAccount, session: Database):
    await lock_admin(session, account)
    if not account.admin or object_id <= 5:
        raise AppError(403, "protected_role", "不可删除内置角色或无权限")
    await locked(session, auth_role, object_id, version)
    if await session.scalar(sa.select(auth_user_role.c.id).where(active(auth_user_role),
            auth_user_role.c.role_id == object_id, auth_user_role.c.valid_until > sa.func.utc_timestamp())):
        raise AppError(409, "role_in_use", "请先解除用户关联")
    for table in (role_permission, role_menu):
        await session.execute(table.update().where(active(table), table.c.role_id == object_id)
            .values(is_deleted=1, **modification(account)))
    await session.execute(role_ai.links.delete().where(role_ai.links.c.role_id == object_id))
    await session.execute(auth_role.update().where(auth_role.c.id == object_id)
        .values(is_deleted=1, **modification(account)))
    await audit_change(session, account, "system:role:delete", object_id, {})
    await session.commit()


@router.post("/roles", status_code=201, summary="创建自定义角色，数据范围为本人")
async def create_role(body: RoleInput, account: CurrentAccount, session: Database):
    return await save_role(body, account, session)


@router.put("/roles/{object_id}", summary="编辑角色与已实现操作、菜单授权，撤销相关用户旧会话")
async def update_role(object_id: PathId, body: RoleInput, account: CurrentAccount, session: Database):
    return await save_role(body, account, session, object_id)


@router.get("/dictionary-types", summary="查询字典类型")
async def dictionary_types(account: CurrentAccount, session: Database):
    require_permission(account, "system:dict:manage")
    rows = (await session.execute(sa.select(dict_type).where(active(dict_type)).order_by(dict_type.c.code))).mappings()
    return [record(row) for row in rows]


async def save_type(body, account, session, object_id=None):
    await dict_writer(session, account)
    if object_id:
        old = await locked(session, dict_type, object_id, body.version)
        if body.code != old["code"]:
            raise AppError(422, "immutable_dictionary_code", "字典编码不能修改")
    object_id = await write_record(session, dict_type, body, object_id, account, "system:dictionary:save")
    await session.commit()
    return {"id": str(object_id)}


@router.post("/dictionary-types", status_code=201, summary="创建字典类型")
async def create_type(body: DictTypeInput, account: CurrentAccount, session: Database):
    return await save_type(body, account, session)


@router.put("/dictionary-types/{object_id}", summary="编辑字典类型，编码保持稳定")
async def update_type(object_id: PathId, body: DictTypeInput, account: CurrentAccount, session: Database):
    return await save_type(body, account, session, object_id)


@router.get("/dictionary-types/{object_id}/items", summary="查询字典类型全部选项")
async def dictionary_items(object_id: PathId, account: CurrentAccount, session: Database):
    require_permission(account, "system:dict:manage")
    rows = (await session.execute(sa.select(dict_item).where(active(dict_item), dict_item.c.type_id == object_id)
        .order_by(dict_item.c.sort_order, dict_item.c.id))).mappings()
    return [record(row) for row in rows]


async def save_item(type_id, body, account, session, object_id=None):
    await dict_writer(session, account)
    parent = await session.scalar(sa.select(dict_type.c.id).where(active(dict_type), dict_type.c.id == type_id).with_for_update())
    if parent is None:
        raise AppError(404, "dictionary_not_found", "字典类型不存在")
    if object_id:
        old = await locked(session, dict_item, object_id, body.version)
        if old["type_id"] != type_id or old["value"] != body.value:
            raise AppError(422, "immutable_dictionary_value", "字典项所属类型和数字值不能修改")
    object_id = await write_record(session, dict_item, body, object_id, account, "system:dictionary:item:save", {"type_id": type_id})
    await session.commit()
    return {"id": str(object_id)}


@router.post("/dictionary-types/{type_id}/items", status_code=201, summary="创建字典项，数字值唯一且稳定")
async def create_item(type_id: PathId, body: DictItemInput, account: CurrentAccount, session: Database):
    return await save_item(type_id, body, account, session)


@router.put("/dictionary-types/{type_id}/items/{object_id}", summary="编辑字典项名称、顺序与状态")
async def update_item(type_id: PathId, object_id: PathId, body: DictItemInput, account: CurrentAccount, session: Database):
    return await save_item(type_id, body, account, session, object_id)


@router.get("/dictionaries/{code}", summary="已登录用户按编码读取启用字典选项")
async def dictionary(code: str, account: CurrentAccount, session: Database):
    rows = (await session.execute(sa.select(dict_item.c.label, dict_item.c.value).join(dict_type, dict_type.c.id == dict_item.c.type_id)
        .where(active(dict_type), active(dict_item), dict_type.c.code == code, dict_type.c.status == 1, dict_item.c.status == 1)
        .order_by(dict_item.c.sort_order, dict_item.c.id))).mappings().all()
    return [dict(row) for row in rows]
