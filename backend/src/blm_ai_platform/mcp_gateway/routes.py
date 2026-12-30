"""MCP管理与手动只读执行闭环；所有入口仅接受平台服务并重新核验浏览器身份"""

import asyncio
from datetime import timedelta
import hashlib
import secrets
import time
from typing import Annotated, Literal
from uuid import UUID

import anyio
import sqlalchemy as sa
from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import SecretStr
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from blm_ai_platform.mcp_gateway.models import audit, builtin_catalog, builtin_tool_config, call, server, tool
from blm_ai_platform.mcp_gateway.business_api import builtin_catalog_query, builtin_catalog_states, configured_api_tools as api_tools, filter_builtin_tools
from blm_ai_platform.mcp_gateway.schemas import CallInput, PublishInput, ServerDeleteInput, ServerEditInput, ServerInput, VersionInput
from blm_ai_platform.shared.tool_schema import encoded, schema_check, validate_value
from blm_ai_platform.mcp_gateway.transport import connection, digest, discover, endpoint_headers, rpc
from blm_ai_platform.shared.browser_auth import BrowserPrincipal, session_cookie_name
from blm_ai_platform.shared.context import get_request_context
from blm_ai_platform.shared.db.dependencies import get_db_session
from blm_ai_platform.shared.db.schema import BUSINESS_TOOL_CONFIG_REVISIONS, MCP_BUILTIN_CATALOG_REVISION, schema_revision_supported
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.authorization import capable, require_capability, resource_allowed, require_resource,log_users
from blm_ai_platform.shared.service_auth import ServiceClaims, require_service_scope
from blm_ai_platform.platform_gateway.access import author, common_filter, iso_date, modification, now_utc

router = APIRouter(prefix="/internal/v1/mcp", tags=["mcp"])
PathId = Annotated[int, Path(gt=0, le=2**63 - 1)]


async def principal(request: Request, claims: Annotated[ServiceClaims, Depends(require_service_scope("mcp:gateway"))]):
    if claims.iss != "platform-gateway":
        raise AppError(403, "mcp_caller_denied", "工具接口仅允许平台网关访问")
    cookie = request.cookies.get(session_cookie_name(request.app.state.settings.environment), "")
    return await request.app.state.internal_client.get_mcp_principal(SecretStr(cookie))


async def database(session: Annotated[AsyncSession, Depends(get_db_session)]):
    revision = await session.scalar(sa.text("SELECT version_num FROM alembic_version"))
    if not schema_revision_supported(revision, agent_definitions_enabled=True):
        raise AppError(503, "mcp_migration_required", "MCP数据库迁移尚未执行")
    try:
        yield session
    except IntegrityError:
        await session.rollback()
        raise AppError(409, "mcp_conflict", "工具版本或幂等键已存在，请刷新记录，不自动重试") from None


Actor = Annotated[BrowserPrincipal, Depends(principal)]
Database = Annotated[AsyncSession, Depends(database)]


def identifier():
    return secrets.randbelow(2**63 - 1) + 1


def administrator(actor):
    require_capability(actor, "mcp:edit")


def allowed(row, actor):
    return capable(actor, "tool:"+row["name"]+":call") and capable(actor, "credential:use") and resource_allowed(
        actor, "mcp_server", row["server_id"], "use_credential")


async def audit_action(db, request, actor, action, target, details):
    await db.execute(audit.insert().values(id=identifier(), action=action, target_id=target,
        details=details, request_id=get_request_context(request).request_id, **author(actor)))


async def load(db, table, target, locked=False):
    query = sa.select(table).where(common_filter(table), table.c.id == target)
    row = (await db.execute(query.with_for_update() if locked else query)).mappings().one_or_none()
    if row is None:
        raise AppError(404, "mcp_record_missing", "MCP记录不存在或不可访问")
    return row


def version_check(row, body):
    if row["lock_version"] != body.version:
        raise AppError(409, "mcp_version_changed", "配置已变化，请刷新后重试")


@router.get("/servers", summary="管理员查看固定MCP服务登记")
async def servers(actor: Actor, db: Database, request: Request, name: Annotated[str, Query(max_length=100)] = ""):
    require_capability(actor,"mcp:read")
    ids=[int(v["resource_id"]) for v in actor.resource_access if v["resource_type"]=="mcp_server" and v["environment"]==actor.environment and v["action"] in {"view","edit","publish"}]
    statement = sa.select(server).where(common_filter(server),server.c.id.in_(ids))
    if name.strip():
        statement = statement.where(sa.func.lower(server.c.name).contains(name.strip().lower(), autoescape=True))
    rows = (await db.execute(statement.order_by(server.c.create_date.desc()).limit(100))).mappings().all()
    items = [dict(id=str(row["id"]), name=row["name"], endpoint=row["endpoint"], owner=row["owner"],
        environment=row["environment"], credential_ref=row["credential_ref"], status=row["status"], version=row["lock_version"]) for row in rows]
    builtin_states = await builtin_catalog_states(db)
    configured = filter_builtin_tools(await api_tools(db, request.app.state.settings), builtin_states)
    builtin = []
    for system in ("AMS", "WMS", "OMS"):
        state = builtin_states.get(system, {})
        service_name = state.get("name") or f"{system} 业务查询服务"
        if state.get("is_deleted") or name.strip().lower() not in service_name.lower():
            continue
        count = sum(item.business_system == system for item in configured)
        builtin.append(dict(id=f"builtin-business-{system.lower()}", name=service_name,
            endpoint=f"/api/v1/mcp/business/mcp/{system.lower()}", owner=state.get("owner") or "平台内置", environment=1,
            credential_ref="", status=int(count > 0), version=state.get("lock_version", 0), builtin=True,
            editable="owner" in state, deletable=bool(state), business_system=system, tool_count=count))
    return dict(items=builtin + items)


@router.post("/servers", summary="登记固定MCP服务，默认停用，不访问远端")
async def register(body: ServerInput, actor: Actor, db: Database, request: Request):
    administrator(actor)
    values = body.model_dump()
    endpoint_headers(request.app.state.settings, values)
    target = identifier()
    await db.execute(server.insert().values(id=target, **values, **author(actor)))
    await audit_action(db, request, actor, "server:register", target, {})
    await db.commit()
    return dict(id=str(target))


@router.post("/servers/{server_id}/edit", summary="更新固定服务名称和负责人")
async def edit_server(server_id: PathId, body: ServerEditInput, actor: Actor, db: Database, request: Request):
    administrator(actor)
    require_resource(actor, "mcp_server", server_id, "edit")
    version_check(await load(db, server, server_id, True), body)
    await db.execute(server.update().where(server.c.id == server_id)
        .values(name=body.name, owner=body.owner, **modification(actor)))
    await audit_action(db, request, actor, "server:edit", server_id, {})
    await db.commit()
    return dict(version=body.version + 1)


@router.post("/servers/{server_id}/enable", summary="启用固定服务，调用时仍需已发布版本与ACL")
async def enable(server_id: PathId, body: VersionInput, actor: Actor, db: Database, request: Request):
    administrator(actor)
    require_resource(actor,"mcp_server",server_id,"edit")
    row = await load(db, server, server_id, True)
    version_check(row, body)
    endpoint_headers(request.app.state.settings, row)
    await db.execute(server.update().where(server.c.id == server_id).values(status=1, **modification(actor)))
    await audit_action(db, request, actor, "server:enable", server_id, {})
    await db.commit()
    return dict(status="enabled")


@router.post("/servers/{server_id}/disable", summary="停用服务，阻止新调用，不撤销已发送请求")
async def disable_server(server_id: PathId, body: VersionInput, actor: Actor, db: Database, request: Request):
    administrator(actor)
    require_resource(actor,"mcp_server",server_id,"edit")
    row = await load(db, server, server_id, True)
    version_check(row, body)
    await db.execute(server.update().where(server.c.id == server_id).values(status=0, **modification(actor)))
    await audit_action(db, request, actor, "server:disable", server_id, {})
    await db.commit()
    return dict(status="disabled")


async def server_tools_for_deletion(db, server_id, *, locked=False):
    statement = sa.select(tool.c.id, tool.c.name, tool.c.lock_version).where(
        common_filter(tool), tool.c.server_id == server_id).order_by(tool.c.id)
    rows = (await db.execute(statement.with_for_update() if locked else statement)).all()
    return [dict(id=str(row.id), name=row.name, version=row.lock_version) for row in rows]


@router.get("/servers/{server_id}/delete-preview", summary="列出删除服务时将一并删除的工具版本")
async def preview_server_deletion(server_id: PathId, actor: Actor, db: Database):
    administrator(actor)
    require_resource(actor, "mcp_server", server_id, "edit")
    row = await load(db, server, server_id)
    affected = await server_tools_for_deletion(db, server_id)
    return dict(version=row["lock_version"], tools=affected, tools_digest=hashlib.sha256(encoded(affected)).hexdigest())


@router.post("/servers/{server_id}/delete", summary="逻辑删除服务及已确认的全部工具版本")
async def delete_server(server_id: PathId, body: ServerDeleteInput, actor: Actor, db: Database, request: Request):
    administrator(actor)
    require_resource(actor, "mcp_server", server_id, "edit")
    row = await load(db, server, server_id, True)
    version_check(row, body)
    affected = await server_tools_for_deletion(db, server_id, locked=True)
    if hashlib.sha256(encoded(affected)).hexdigest() != body.tools_digest:
        raise AppError(409, "mcp_server_tools_changed", "关联工具已变化，请关闭弹窗后重新查看删除清单")
    await db.execute(tool.update().where(common_filter(tool), tool.c.server_id == server_id)
        .values(is_deleted=1, status=2, **modification(actor)))
    await db.execute(server.update().where(common_filter(server), server.c.id == server_id)
        .values(is_deleted=1, status=0, **modification(actor)))
    await audit_action(db, request, actor, "server:delete", server_id, dict(tool_ids=[item["id"] for item in affected]))
    await db.commit()
    return dict(status="deleted", deleted_tool_count=len(affected))


@router.post("/servers/{server_id}/discover", summary="发现远程工具并保存不可变待审核快照，不自动发布")
async def discovery(server_id: PathId, body: VersionInput, actor: Actor, db: Database, request: Request):
    administrator(actor)
    require_resource(actor,"mcp_server",server_id,"edit")
    row = dict(await load(db, server, server_id))
    if row["credential_ref"]:
        require_capability(actor,"credential:use")
        require_resource(actor,"mcp_server",server_id,"use_credential")
    version_check(row, body)
    if row["status"] != 1:
        raise AppError(409, "mcp_server_disabled", "请先启用服务")
    await db.rollback()
    try:
        async with connection(request.app.state.mcp_http, request.app.state.settings, row) as headers:
            snapshots = await discover(request.app.state.mcp_http, row, headers)
    except TimeoutError:
        raise AppError(504, "mcp_timeout", "MCP发现超时，未发布任何工具") from None
    current = await load(db, server, server_id, True)
    version_check(current, body)
    existing = set((await db.execute(sa.select(tool.c.snapshot_digest).where(
        tool.c.tenant_id == 0, tool.c.server_id == server_id))).scalars().all())
    added = 0
    for snapshot in snapshots:
        fingerprint = digest(row, snapshot)
        if fingerprint not in existing:
            await db.execute(tool.insert().values(id=identifier(), server_id=server_id, name=snapshot["name"],
                snapshot_digest=fingerprint, snapshot=snapshot, **author(actor)))
            added += 1
    await audit_action(db, request, actor, "server:discover", server_id, dict(discovered=len(snapshots), added=added))
    await db.commit()
    return dict(discovered=len(snapshots), added=added)


async def builtin_state_for_change(db, actor, system, *, capability="mcp:edit", locked=False):
    require_capability(actor, capability)
    if not actor.admin:
        raise AppError(403, "mcp_builtin_admin_required", "仅平台管理员可修改内置 MCP 配置")
    revision = await db.scalar(sa.text("SELECT version_num FROM alembic_version"))
    if revision not in {
        MCP_BUILTIN_CATALOG_REVISION, *BUSINESS_TOOL_CONFIG_REVISIONS,
    }:
        raise AppError(503, "mcp_builtin_catalog_migration_required", "内置 MCP 修改需要完成 0034 迁移及授权")
    statement = builtin_catalog_query(revision).where(builtin_catalog.c.business_system == system.upper())
    state = (await db.execute(statement.with_for_update() if locked else statement)).mappings().one_or_none()
    if not state or state["is_deleted"]:
        raise AppError(404, "mcp_builtin_server_missing", "内置 MCP 服务不存在或已删除")
    return state


async def builtin_tools_for_deletion(db, settings, state):
    system = state["business_system"]
    current = filter_builtin_tools(await api_tools(db, settings), {system: state})
    return [dict(id=tool.name, name=tool.title or tool.name) for tool in current if tool.business_system == system]


@router.post("/builtin/servers/{system}/edit", summary="更新内置业务服务名称和负责人")
async def edit_builtin_server(system: Literal["ams", "wms", "oms"], body: ServerEditInput,
                              actor: Actor, db: Database, request: Request):
    state = await builtin_state_for_change(db, actor, system, locked=True)
    if "owner" not in state:
        raise AppError(503, "mcp_profile_migration_required", "编辑内置服务需要完成 0038 迁移")
    version_check(state, body)
    await db.execute(builtin_catalog.update().where(builtin_catalog.c.business_system == system.upper())
        .values(name=body.name, owner=body.owner, lock_version=body.version + 1))
    await audit_action(db, request, actor, "builtin_server:edit", 0, dict(system=system.upper()))
    await db.commit()
    return dict(version=body.version + 1)


@router.get("/builtin/servers/{system}/delete-preview", summary="列出将与内置服务一并删除的业务工具")
async def preview_builtin_server_deletion(system: Literal["ams", "wms", "oms"], actor: Actor, db: Database, request: Request):
    state = await builtin_state_for_change(db, actor, system)
    affected = await builtin_tools_for_deletion(db, request.app.state.settings, state)
    return dict(version=state["lock_version"], tools=affected, tools_digest=hashlib.sha256(encoded(affected)).hexdigest())


@router.post("/builtin/servers/{system}/delete", summary="删除内置服务及其下所有业务工具")
async def delete_builtin_server(system: Literal["ams", "wms", "oms"], body: ServerDeleteInput, actor: Actor,
    db: Database, request: Request):
    state = await builtin_state_for_change(db, actor, system, locked=True)
    version_check(state, body)
    affected = await builtin_tools_for_deletion(db, request.app.state.settings, state)
    if hashlib.sha256(encoded(affected)).hexdigest() != body.tools_digest:
        raise AppError(409, "mcp_server_tools_changed", "关联工具已变化，请关闭弹窗后重新查看删除清单")
    await db.execute(builtin_catalog.update().where(builtin_catalog.c.business_system == system.upper())
        .values(is_deleted=1, lock_version=body.version + 1))
    await audit_action(db, request, actor, "builtin_server:delete", 0, dict(system=system.upper(), tools=[item["id"] for item in affected]))
    await db.commit()
    return dict(status="deleted", deleted_tool_count=len(affected))


@router.post("/builtin/servers/{system}/tools/{name}/delete", summary="删除单个内置业务工具")
async def delete_builtin_tool(system: Literal["ams", "wms", "oms"], name: Annotated[str, Path(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$")],
    body: VersionInput, actor: Actor, db: Database, request: Request):
    state = await builtin_state_for_change(db, actor, system, capability="mcp:publish", locked=True)
    version_check(state, body)
    if name not in {item["id"] for item in await builtin_tools_for_deletion(db, request.app.state.settings, state)}:
        raise AppError(404, "mcp_builtin_tool_missing", "内置 MCP 工具不存在或已删除")
    await db.execute(builtin_catalog.update().where(builtin_catalog.c.business_system == system.upper())
        .values(removed_tools=[*state["removed_tools"], name], lock_version=body.version + 1))
    await audit_action(db, request, actor, "builtin_tool:delete", 0, dict(system=system.upper(), tool=name))
    await db.commit()
    return dict(status="deleted")


@router.get("/tools", summary="只返回当前主体已获准的发布工具，管理员同时查看待审核快照")
async def tools(actor: Actor, db: Database, request: Request, name: Annotated[str, Query(max_length=100)] = ""):
    statement = (sa.select(tool, server.c.name.label("server_name"), server.c.status.label("server_status"))
        .select_from(tool.join(server, tool.c.server_id == server.c.id)).where(common_filter(tool), common_filter(server)))
    if name.strip():
        statement = statement.where(sa.func.lower(tool.c.name).contains(name.strip().lower(), autoescape=True))
    rows = (await db.execute(statement.order_by(tool.c.create_date.desc(), tool.c.id.desc()).limit(500))).mappings().all()
    items = [dict(id=str(row["id"]), server_id=str(row["server_id"]), server_name=row["server_name"],
        name=row["name"], snapshot=row["snapshot"], digest=row["snapshot_digest"], status=row["status"],
        server_status=row["server_status"], version=row["lock_version"], available=row["status"] == 1 and row["server_status"] == 1 and allowed(row, actor),
        acl=row["acl"] if actor.admin else None, review_note=row["review_note"] if actor.admin else "")
        for row in rows if capable(actor,"mcp:read") and resource_allowed(actor,"mcp_server",row["server_id"],"view") or row["status"] == 1 and row["server_status"] == 1 and allowed(row, actor)]
    configured = []
    builtin_states = await builtin_catalog_states(db)
    for item in filter_builtin_tools(await api_tools(db, request.app.state.settings), builtin_states):
        if name.strip().lower() not in (item.name + " " + item.title).lower():
            continue
        snapshot = dict(name=item.name, title=item.title, description=item.description, inputSchema=item.inputSchema,
            annotations=dict(readOnlyHint=True, destructiveHint=False))
        state = builtin_states.get(item.business_system, {})
        configured.append(dict(id="builtin:" + item.name, server_id=f"builtin-business-{item.business_system.lower()}",
            server_name=state.get("name") or f"{item.business_system} 业务查询服务",
            name=item.title or item.name, snapshot=snapshot, digest=hashlib.sha256(encoded(snapshot)).hexdigest(),
            status=1, server_status=1, version=state.get("lock_version", 0), available=False, acl=None, review_note="",
            builtin=True, deletable=bool(state), business_system=item.business_system))
    return dict(items=configured + items)


@router.post("/tools/{tool_id}/publish", summary="确认只读公共资源并发布固定版本ACL，默认不给管理员执行特权")
async def publish(tool_id: PathId, body: PublishInput, actor: Actor, db: Database, request: Request):
    require_capability(actor,"mcp:publish")
    initial = await load(db, tool, tool_id)
    require_resource(actor,"mcp_server",initial["server_id"],"publish")
    await load(db, server, initial["server_id"], True)
    row = await load(db, tool, tool_id, True)
    version_check(row, body)
    snapshot = row["snapshot"]
    annotations = snapshot.get("annotations", {})
    if not isinstance(annotations, dict) or annotations.get("readOnlyHint") is not True or annotations.get("destructiveHint") is True:
        raise AppError(422, "mcp_readonly_required", "工具须声明只读，并由管理员核查公共资源与真实副作用")
    if not body.readonly_public_confirmed or not body.review_note.strip():
        raise AppError(422, "mcp_readonly_required", "须确认只读公共资源并填写核查依据")
    schema_check(snapshot.get("inputSchema"))
    if snapshot["inputSchema"]["type"] != "object":
        raise AppError(422, "mcp_schema_unsupported", "工具输入Schema须为对象")
    if "outputSchema" in snapshot:
        schema_check(snapshot["outputSchema"])
    if any(body.acl.model_dump().values()):
        raise AppError(422,"legacy_acl_retired","工具发布不再授予ACL，请到权限中心申请工具能力和连接使用动作")
    await db.execute(tool.update().where(tool.c.id == tool_id).values(status=1,
        review_note=body.review_note, **modification(actor)))
    await audit_action(db, request, actor, "tool:publish", tool_id, dict(digest=row["snapshot_digest"]))
    await db.commit()
    return dict(status="published")


@router.post("/tools/{tool_id}/disable", summary="停用工具版本并保留历史快照和调用记录")
async def disable_tool(tool_id: PathId, body: VersionInput, actor: Actor, db: Database, request: Request):
    require_capability(actor,"mcp:publish")
    initial = await load(db, tool, tool_id)
    require_resource(actor,"mcp_server",initial["server_id"],"publish")
    await load(db, server, initial["server_id"], True)
    row = await load(db, tool, tool_id, True)
    version_check(row, body)
    await db.execute(tool.update().where(tool.c.id == tool_id).values(status=2, **modification(actor)))
    await audit_action(db, request, actor, "tool:disable", tool_id, {})
    await db.commit()
    return dict(status="disabled")


@router.post("/tools/{tool_id}/delete", summary="逻辑删除指定工具版本，保留历史调用及审计")
async def delete_tool(tool_id: PathId, body: VersionInput, actor: Actor, db: Database, request: Request):
    require_capability(actor, "mcp:publish")
    initial = await load(db, tool, tool_id)
    require_resource(actor, "mcp_server", initial["server_id"], "publish")
    await load(db, server, initial["server_id"], True)
    row = await load(db, tool, tool_id, True)
    version_check(row, body)
    await db.execute(tool.update().where(common_filter(tool), tool.c.id == tool_id)
        .values(is_deleted=1, status=2, **modification(actor)))
    await audit_action(db, request, actor, "tool:delete", tool_id, dict(server_id=str(initial["server_id"])))
    await db.commit()
    return dict(status="deleted")


async def execution_state(db, actor, tool_id):
    initial = await load(db, tool, tool_id)
    source = dict(await load(db, server, initial["server_id"], True))
    row = dict(await load(db, tool, tool_id, True))
    if source["status"] != 1 or row["status"] != 1 or not allowed(row, actor):
        raise AppError(403, "mcp_tool_denied", "工具已停用、未发布或当前身份不在授权范围")
    return row, source


@router.post("/tools/{tool_id}/call", summary="幂等手动调用公司公共只读工具，重新核验版本与ACL，不调用模型")
async def invoke(tool_id: PathId, body: CallInput, actor: Actor, db: Database, request: Request):
    target, started, outcome, error_code, size = None, time.monotonic(), 8, "mcp_interrupted", 0
    try:
        raw = encoded(body.arguments)
        if len(raw) > 16384:
            raise AppError(422, "mcp_arguments_too_large", "工具参数不得超过16KiB")
        fingerprint = hashlib.sha256(raw).hexdigest()
        row, source = await execution_state(db, actor, tool_id)
        previous = (await db.execute(sa.select(call).where(common_filter(call), call.c.user_id == int(actor.id),
            call.c.request_key == str(body.request_key)))).mappings().one_or_none()
        if previous:
            if previous["tool_id"] != tool_id or previous["arguments_digest"] != fingerprint:
                raise AppError(409, "mcp_idempotency_conflict", "调用键已用于其他版本或参数")
            return dict(id=str(previous["id"]), status=previous["status"], replayed=True, result=None)
        validate_value(body.arguments, row["snapshot"]["inputSchema"])
        endpoint_headers(request.app.state.settings, source)
        await db.execute(call.update().where(call.c.server_id == source["id"], call.c.status == 1,
            call.c.create_date < now_utc() - timedelta(seconds=60)).values(status=8, error_code="mcp_interrupted", **modification(actor)))
        active = await db.scalar(sa.select(sa.func.count()).select_from(call).where(
            common_filter(call), call.c.server_id == source["id"], call.c.status == 1))
        if active >= 4:
            raise AppError(429, "mcp_concurrency_limit", "该MCP服务已有4个执行中请求")
        target = identifier()
        # 登记执行意图后才访问远端；崩溃后同一幂等键只查状态，不自动重发
        with anyio.CancelScope(shield=True):
            await db.execute(call.insert().values(id=target, user_id=int(actor.id), department_id=int(actor.department_id),
                tool_id=tool_id, server_id=source["id"], request_key=str(body.request_key), arguments_digest=fingerprint,
                request_id=get_request_context(request).request_id, status=1, **author(actor)))
            await db.commit()
        async with connection(request.app.state.mcp_http, request.app.state.settings, source) as headers:
            current = await discover(request.app.state.mcp_http, source, headers)
            found = next((item for item in current if item["name"] == row["name"]), None)
            if found is None or digest(source, found) != row["snapshot_digest"]:
                raise AppError(409, "mcp_tool_changed", "远程工具契约已变化，请重新发现和审核发布")
            refreshed = await request.app.state.internal_client.get_mcp_principal(SecretStr(request.cookies.get(
                session_cookie_name(request.app.state.settings.environment), "")))
            if refreshed.id != actor.id:
                raise AppError(401, "login_required", "当前会话主体已变化，请重新登录")
            actor = refreshed
            latest, current_source = await execution_state(db, actor, tool_id)
            if latest["snapshot_digest"] != row["snapshot_digest"] or current_source["lock_version"] != source["lock_version"]:
                raise AppError(409, "mcp_version_changed", "工具服务在调用前已变化")
            await db.rollback()
            result, _ = await rpc(request.app.state.mcp_http, source["endpoint"], headers,
                "tools/call", dict(name=row["name"], arguments=body.arguments))
        size = len(encoded(result))
        if size > 65536 or type(result.get("isError", False)) is not bool or not isinstance(result.get("content"), list):
            raise AppError(502, "mcp_contract_error", "工具结果超限或结构无效")
        if any(not isinstance(item, dict) or item.get("type") != "text" or not isinstance(item.get("text"), str) for item in result["content"]):
            raise AppError(502, "mcp_contract_error", "首期只接受文本工具结果")
        if result.get("isError"):
            raise AppError(502, "mcp_tool_error", "工具执行失败，错误正文不进入审计")
        if "outputSchema" in row["snapshot"]:
            try:
                validate_value(result.get("structuredContent"), row["snapshot"]["outputSchema"])
            except AppError:
                raise AppError(502, "mcp_contract_error", "工具结构化结果不符合发布Schema") from None
        outcome, error_code = (2 if result["content"] or result.get("structuredContent") else 3), ""
        return dict(id=str(target), status=outcome, replayed=False, result={key: result[key]
            for key in ("content", "structuredContent", "isError") if key in result})
    except (AppError, TimeoutError) as error:
        if isinstance(error, TimeoutError):
            error = AppError(504, "mcp_timeout", "MCP总调用超时，不自动重试")
        error_code = error.code
        outcome = 4 if error.status_code in {401, 403, 409, 422, 429} else 5 if error.status_code == 504 else 7 if error.code in {"mcp_contract_error", "mcp_result_too_large"} else 6
        if target is None:
            with anyio.CancelScope(shield=True):
                await db.rollback()
                await audit_action(db, request, actor, "tool:denied", tool_id, dict(error_code=error_code))
                await db.commit()
        raise error
    finally:
        if target is not None:
            with anyio.CancelScope(shield=True):
                await db.rollback()
                await db.execute(call.update().where(call.c.id == target, call.c.status == 1).values(
                    status=outcome, error_code=error_code, result_bytes=size,
                    elapsed_ms=int((time.monotonic() - started) * 1000), **modification(actor)))
                await db.commit()


CALL_ACTIONS = ("business:tool:call", "agent:tool:call", "tool:denied")


@router.get("/calls", summary="按日志可见范围合并外部和内置工具调用")
async def calls(actor: Actor, db: Database, page: Annotated[int, Query(ge=1, le=100000)] = 1,
    request_id: Annotated[str, Query(max_length=100)] = "", status: Annotated[int | None, Query(ge=1, le=8)] = None):
    users = log_users(actor, "metadata") if capable(actor, "log:metadata:read") else set()
    state = audit.c.details["status"].as_string()
    audit_status = sa.case(
        (audit.c.action == "tool:denied", 4),
        (state == "rejected", 4),
        (sa.or_(state == "timeout", audit.c.details["error_code"].as_string() == "business_api_timeout"), 5),
        (audit.c.details["error_code"].as_string().in_(("business_api_response_invalid", "business_tool_result_too_large")), 7),
        (state == "failed", 6),
        (state == "interrupted", 8),
        (sa.and_(state == "succeeded", audit.c.details["returned"].as_integer() == 0), 3),
        (sa.or_(state == "succeeded", audit.c.action == "agent:tool:call"), 2), else_=8)

    def records(table, user, outcome):
        query = sa.select(table.c.id, table.c.create_date, sa.literal(int(table is audit)).label("logged"),
                          outcome.label("status")).where(common_filter(table))
        if "*" not in users:
            query = query.where(user.in_([int(actor.id)] + [int(v) for v in users if v.isdigit()]))
        if request_id.strip():
            query = query.where(table.c.request_id == request_id.strip())
        if status is not None:
            query = query.where(outcome == status)
        return query

    history = sa.union_all(records(call, call.c.user_id, call.c.status),
        records(audit, audit.c.create_user_id, audit_status).where(audit.c.action.in_(CALL_ACTIONS))).subquery()
    order = (history.c.create_date.desc(), history.c.id.desc(), history.c.logged.desc())
    rows = (await db.execute(sa.select(history).order_by(*order).offset((page - 1) * 20).limit(20))).mappings().all()
    total = await db.scalar(sa.select(sa.func.count()).select_from(history))
    # 只为当前页读取详情，两个表的主键可能相同。
    lookup = {}
    for logged, table in enumerate((call, audit)):
        ids = [row["id"] for row in rows if row["logged"] == logged]
        if ids:
            for record in (await db.execute(sa.select(table).where(table.c.id.in_(ids)))).mappings():
                lookup[logged, record["id"]] = record
    remote_ids = {r["tool_id"] if not logged else r["target_id"] for (logged, _), r in lookup.items()
                  if not logged or r["action"] == "tool:denied"}
    names = dict((await db.execute(sa.select(tool.c.id, tool.c.name).where(tool.c.id.in_(remote_ids)))).all()) if remote_ids else {}
    catalog = {}
    codes = {r["details"]["tool"] for (logged, _), r in lookup.items() if logged and (r["details"] or {}).get("tool")}
    if codes and await db.scalar(sa.text("SELECT version_num FROM alembic_version")) in BUSINESS_TOOL_CONFIG_REVISIONS:
        c = builtin_tool_config.c
        configs = await db.execute(sa.select(c.name, c.business_system, c.definition["title"].as_string().label("title"))
                                   .where(c.name.in_(codes)))
        catalog = {config.name: config for config in configs}
    items = []
    for index in rows:
        logged = index["logged"]
        row = lookup[logged, index["id"]]
        meta = (row["details"] or {}) if logged else row
        action = row.get("action")
        remote_id = row["target_id"] if action == "tool:denied" else row.get("tool_id")
        code = meta.get("tool")
        config = catalog.get(code)
        source = "manual" if remote_id else "agent" if action == "agent:tool:call" else meta.get("source", "history")
        items.append(dict(id=str(row["id"]), tool_id=str(remote_id) if remote_id else code,
            tool_name=names.get(remote_id) or meta.get("title") or (config.title if config else code),
            business_system=meta.get("system") or (config.business_system if config else None),
            source=source, user_id=str(row["create_user_id"] if logged else row["user_id"]),
            user_name=row["create_user_name"], status=index["status"], error_code=meta.get("error_code", ""),
            request_key=row.get("request_key"), request_id=row["request_id"], elapsed_ms=meta.get("elapsed_ms"),
            result_bytes=meta.get("result_bytes"), returned=meta.get("returned"),
            argument_names=meta.get("argument_names"), arguments_digest=meta.get("arguments_digest"),
            conversation_id=meta.get("conversation_id"), run_id=str(row["target_id"]) if source == "agent" else meta.get("run_id"),
            created_at=iso_date(row["create_date"])))
    return dict(items=items, total=total, page=page)


@router.get("/tools/{tool_id}/calls/{request_key}", summary="只读查询本人幂等调用状态，未登记也不触发执行")
async def call_state(tool_id: PathId, request_key: UUID, actor: Actor, db: Database):
    row = (await db.execute(sa.select(call).where(common_filter(call), call.c.user_id == int(actor.id),
        call.c.tool_id == tool_id, call.c.request_key == str(request_key)))).mappings().one_or_none()
    if row is None:
        raise AppError(404, "mcp_call_missing", "未查到本次调用，请核对调用记录后再决定是否发起新调用")
    return dict(id=str(row["id"]), status=row["status"], replayed=True, result=None)


@router.get("/audits", summary="管理员读取MCP配置与拒绝审计，不返回工具正文或凭据")
async def audits(actor: Actor, db: Database, page: Annotated[int, Query(ge=1, le=100000)] = 1,
    request_id: Annotated[str, Query(max_length=100)] = "", action: Annotated[str, Query(max_length=128)] = ""):
    require_capability(actor,"log:metadata:read")
    users=log_users(actor,"metadata")
    condition=sa.and_(common_filter(audit), audit.c.action.not_in(CALL_ACTIONS))
    if "*" not in users:condition=sa.and_(condition,audit.c.create_user_id.in_([int(actor.id)]+[int(v) for v in users if v.isdigit()]))
    if request_id.strip():
        condition = sa.and_(condition, audit.c.request_id == request_id.strip())
    if action.strip():
        condition = sa.and_(condition, audit.c.action.startswith(action.strip(), autoescape=True))
    rows = (await db.execute(sa.select(audit).where(condition).order_by(audit.c.create_date.desc(), audit.c.id.desc())
        .offset((page - 1) * 20).limit(20))).mappings().all()
    total = await db.scalar(sa.select(sa.func.count()).select_from(audit).where(condition))
    return dict(items=[dict(id=str(row["id"]), action=row["action"], target_id=str(row["target_id"]),
        request_id=row["request_id"], details=row["details"], created_at=iso_date(row["create_date"])) for row in rows], total=total, page=page)
