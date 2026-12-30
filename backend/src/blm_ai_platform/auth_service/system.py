"""用户复用身份模块，提供数据库角色、导航及字典管理，所有变更保留审计"""

import os
import platform
import secrets
import time
from pathlib import Path
from typing import Literal

import psutil
import sqlalchemy as sa
from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.exc import IntegrityError

from blm_ai_platform.auth_service.management import PathId, VersionInput, require_permission
from blm_ai_platform.auth_service.models import auth_role, auth_user_role, feishu_identity, local_credential, platform_user
from blm_ai_platform.auth_service.permissions import audit_change, lock_admin, modification
from blm_ai_platform.auth_service.routes import CurrentAccount, Database
from blm_ai_platform.auth_service.system_catalog import ADMIN_ONLY, ICONS, PERMISSIONS, ROUTES, WELCOME_ENTRY_MENUS, tool_permissions
from blm_ai_platform.auth_service.system_models import dict_item, dict_type, role_menu, role_permission, system_menu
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
    values = body.model_dump(exclude={"version", "permissions", "menu_ids"}) | (extra or {})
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
    details = values | ({"permissions": body.permissions, "menu_ids": body.menu_ids} if isinstance(body, RoleInput) else {})
    await audit_change(session, account, action, object_id, details)
    return object_id


async def dict_writer(session, account):
    require_permission(account,"system:dict:manage")
    await lock_admin(session,account)


@router.get("/catalog", summary="查询可配置的真实路由、图标和操作，不支持任意代码注入")
async def catalog(account: CurrentAccount, session: Database):
    if not capable(account,"system:menu:manage") and not capable(account,"system:role:manage"):
        raise AppError(403,"permission_denied","没有配置目录查看能力")
    known = {**PERMISSIONS, **await tool_permissions(session)}
    return {"routes": ROUTES, "icons": ICONS,
            "permissions": [{"code": code, "name": name, "admin_only": code in ADMIN_ONLY} for code, name in known.items()]}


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
        if row["kind"] != 2 or (not account.admin and row["id"] not in granted and row["path"] not in ("/permissions", "/")):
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
    protected = {30, 101, 303, 304}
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
    return [record(row) | {"id": row["id"], "builtin": row["id"] <= 5,
        "permissions": [permission for role_id, permission in grants if role_id == row["id"]],
        "menu_ids": [str(menu_id) for role_id, menu_id in links if role_id == row["id"]]} for row in rows]


async def save_role(body, account, session, object_id=None):
    require_permission(account, "system:role:manage")
    await lock_admin(session, account)
    known = PERMISSIONS.keys() | (await tool_permissions(session)).keys()
    if len(set(body.permissions)) != len(body.permissions) or set(body.permissions)-known:
        raise AppError(422, "invalid_permission", "权限码不存在或重复")
    if object_id != 4 and "*" in body.permissions:
        raise AppError(403, "root_permission_protected", "全局能力仅供现有根管理员角色")
    previous = set((await session.scalars(sa.select(role_permission.c.permission).where(
        active(role_permission), role_permission.c.role_id == object_id))).all()) if object_id else set()
    additions = set(body.permissions) - previous
    if additions:
        raise AppError(409, "role_approval_required", "角色新增能力须到权限中心申请独立审批；可先保存无新增能力的角色")
    if not account.admin:
        from blm_ai_platform.auth_service.governance import boundary
        members=(await session.execute(sa.select(platform_user.c.id,platform_user.c.department_id).join(
            auth_user_role,auth_user_role.c.user_id==platform_user.c.id).where(active(platform_user),
            active(auth_user_role),auth_user_role.c.role_id==object_id))).mappings().all()
        if not members: members=[dict(id=account.id,department_id=account.department_id)]
        for member in members:
            await boundary(session,account,member,permissions=body.permissions,roles=[object_id] if object_id else [])
    if object_id:
        old = await locked(session, auth_role, object_id, body.version)
        if body.code != old["code"]:
            raise AppError(422, "immutable_role_code", "角色编码不能修改")
        if object_id <= 5 and body.status != 1:
            raise AppError(409, "builtin_role", "内置角色不能停用")
        if object_id == 4 and "*" not in body.permissions:
            raise AppError(409, "protected_administrator", "根管理员必须保留全局能力")
    menu_ids = set(body.menu_ids)
    available = set((await session.scalars(sa.select(system_menu.c.id).where(active(system_menu), system_menu.c.id.in_(menu_ids)))).all())
    if menu_ids != available:
        raise AppError(422, "invalid_menu", "菜单不存在")
    if (object_id == 4 and 101 not in menu_ids) or (object_id != 4 and not menu_ids.intersection({101, 102})):
        raise AppError(422, "required_home", "须保留欢迎页菜单；其他角色也可沿用逻辑模型菜单")
    object_id = await write_record(session, auth_role, body, object_id, account, "system:role:save")
    for table, field, values in [(role_permission, "permission", body.permissions), (role_menu, "menu_id", list(menu_ids))]:
        await session.execute(table.update().where(table.c.role_id == object_id, table.c.tenant_id == 0).values(is_deleted=1, **modification(account)))
        for value in values:
            statement = insert(table).values(id=secrets.randbelow(2**63-1)+1, role_id=object_id, **{field:value},
                create_user_id=account.id, create_user_name=account.username, **modification(account))
            await session.execute(statement.on_duplicate_key_update(is_deleted=0, **modification(account)))
    affected = sa.select(auth_user_role.c.user_id).where(active(auth_user_role), auth_user_role.c.role_id == object_id)
    await session.execute(platform_user.update().where(active(platform_user), platform_user.c.id.in_(affected)).values(
        session_version=platform_user.c.session_version+1, lock_version=platform_user.c.lock_version+1, **modification(account)))
    await session.commit()
    return {"id": object_id}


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
