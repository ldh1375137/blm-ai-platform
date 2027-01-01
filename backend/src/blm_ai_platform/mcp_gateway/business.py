"""业务账号绑定允许只读查库，业务查询统一经配置工具调用远端业务API"""

import hashlib
import time

import anyio
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator
import sqlalchemy as sa

from blm_ai_platform.mcp_gateway.models import business_scope
from blm_ai_platform.mcp_gateway.routes import Actor, Database, PathId, audit_action
from blm_ai_platform.mcp_gateway.wms_database import account_page, account_summaries, source_settings, user_scope
from blm_ai_platform.platform_gateway.access import author, common_filter, modification
from blm_ai_platform.shared.browser_auth import session_cookie_name
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.authorization import capable, require_capability, resource_allowed, require_resource, environment_id
from blm_ai_platform.mcp_gateway.business_api import active_api_tools
from blm_ai_platform.shared.business_contracts import RETURN_LOOKUPS, WINDOW_TOOLS, window_resources
from blm_ai_platform.shared.tool_schema import encoded, validate_value
from blm_ai_platform.mcp_gateway.business_sessions import check_identity, proxy_token, selection_key, session_storage
from blm_ai_platform.mcp_gateway.business_renewal import clear as clear_credential, pause_rejected, tool_token as authorized_token
from blm_ai_platform.shared.agent_contracts import AgentToolInput
from blm_ai_platform.shared.service_auth import ServiceClaims, require_service_scope

router = APIRouter(prefix="/internal/v1/mcp/business", tags=["mcp-business-permissions"])


@router.post("/agent-tool", summary="按活跃Agent租约复核主体并调用固定只读业务工具")
async def agent_tool(body: AgentToolInput, request: Request, db: Database,
    claims: Annotated[ServiceClaims, Depends(require_service_scope("agent:tools"))]):
    if claims.iss != "platform-gateway":
        raise AppError(403, "service_scope_denied", "仅平台执行边界可委派工具")
    actor = await request.app.state.internal_client.agent_principal(
        body.model_dump(exclude={"name", "contract_hash", "arguments"}))
    from blm_ai_platform.platform_gateway.agents import canonical_hash
    tool = next((item for item in await active_api_tools(db, request.app.state.settings) if item.name == body.name), None)
    if not tool or canonical_hash(tool.model_dump(mode="json")) != body.contract_hash:
        raise AppError(409, "agent_tool_changed", "执行时工具契约已变化")
    return await execute_business_tool(request, db, actor, tool, body.arguments, agent_run=body.run_id)


@router.post("/catalog", summary="仅供业务 MCP 复核启用的只读工具契约")
async def business_catalog(request: Request, db: Database,
    claims: Annotated[ServiceClaims, Depends(require_service_scope("business:catalog:read"))],
    system: Literal["ams", "wms", "oms"], name: str = ""):
    if claims.iss != "business-mcp":
        raise AppError(403, "service_scope_denied", "仅业务 MCP 可读取执行契约")
    tools = await active_api_tools(db, request.app.state.settings)
    return dict(tools=[tool for tool in tools if tool.business_system.lower() == system and (not name or tool.name == name)])


async def call_api_tool(client, tool, arguments, scope, token):
    """委派单次查询，仅传绑定 ID 和本次查询涉及的资源，不下发完整授权列表。"""
    validate_value(arguments, tool.inputSchema)
    resources = window_resources(arguments, scope) if tool.name in WINDOW_TOOLS else {}
    rpc_id = uuid4().hex
    delegation = dict(oms_owner_id=scope.get("oms_owner_id"), binding_id=scope["binding"]["id"], resources=resources,
        contract_hash=hashlib.sha256(encoded(tool.model_dump(mode="json"))).hexdigest(),
        token=token.get_secret_value())
    body = dict(jsonrpc="2.0", id=rpc_id, method="tools/call",
        params=dict(name=tool.name, arguments=arguments, _meta=delegation))
    response = await client.business_request("business-mcp", "/internal/v1/mcp/" + tool.business_system.lower(),
        "business:tools", body, timeout=34)
    result = response.get("result")
    if (response.get("jsonrpc") != "2.0" or response.get("id") != rpc_id or not isinstance(result, dict)
            or result.get("isError") is not False or not isinstance(result.get("structuredContent"), dict)):
        raise AppError(502, "business_api_response_invalid", "业务 MCP 工具响应无效")
    data = result["structuredContent"]
    if len(encoded(data)) > 60000:
        raise AppError(502, "business_tool_result_too_large", "业务 MCP 工具结果超过限制")
    return data


ORDER_LOOKUPS = {
    "outbound_progress": ("outbound", "order_no", "orderNo"),
    "oms_outbound_progress": ("outbound", "order_no", "orderNo"),
    "wms_inbound_progress": ("inbound", "order_no", "orderNo"),
    "oms_inbound_progress": ("inbound", "order_no", "orderNo"),
    "wms_query_returns": ("return", "return_no", "returnNo"),
    "oms_query_returns": ("return", "return_no", "returnNo"),
}


async def execute_business_tool(request, db, actor, tool, arguments, *, agent_run=None):
    started = time.monotonic()
    employee_token = None
    source = "agent" if agent_run else "chat" if request.headers.get("X-Chat-Run") else "direct"
    details = dict(tool=tool.name, title=tool.title, system=tool.business_system, source=source,
        arguments_digest=hashlib.sha256(encoded(arguments)).hexdigest(), status="interrupted")
    if isinstance(arguments, dict):
        details["argument_names"] = [key for key in tool.inputSchema.get("properties", {}) if key in arguments]
    if agent_run:
        details["run_id"] = str(agent_run)
    elif source == "chat":
        details.update(run_id=request.headers["X-Chat-Run"], conversation_id=request.headers.get("X-Chat-Conversation"))
    try:
        require_capability(actor, "tool:" + tool.name + ":call")
        require_capability(actor, "credential:use")
        require_resource(actor, "connector", {"AMS": 1, "WMS": 2, "OMS": 3}[tool.business_system],
            "use_credential", environment_id(request.app.state.settings))
        scope = await effective_scope(db, request.app.state.settings, actor, resolve=tool.name in WINDOW_TOOLS or tool.business_system == "OMS")
        if scope.get("binding"):
            details["business_user_id"] = scope["binding"]["id"]
        employee_token = token = await authorized_token(request, actor, scope)
        # 只接受同一次运行内、已授权 WMS 精确查询返回的货主，不接受模型指定身份。
        lookup = ORDER_LOOKUPS.get(tool.name)
        evidence = None
        if lookup and details.get("run_id") and isinstance(arguments, dict) and scope.get("binding"):
            kind, argument, field = lookup
            number = arguments.get(argument)
            if isinstance(number, str) and number.strip():
                digest = hashlib.sha256(encoded([source, details["run_id"], kind, number])).hexdigest()
                evidence = selection_key(request, actor, scope, token) + ":order:" + digest
        if tool.business_system == "OMS":
            validate_value(arguments, tool.inputSchema)
            owner = await session_storage(request).get(evidence) if evidence else None
            owner, token = await proxy_token(request, actor, scope, token, owner)
            details["owner_id"] = owner
            scope = dict(scope, oms_owner_id=owner)
        # 重新核对同票退件时先撤销上次的货主依据，失败或多票都不能沿用。
        if evidence and tool.name == "wms_query_returns":
            await session_storage(request).delete(evidence)
        data = await call_api_tool(request.app.state.internal_client, tool, arguments, scope, token)
        if tool.name in RETURN_LOOKUPS:
            key, field_name = RETURN_LOOKUPS[tool.name]
            rows = data.get("rows")
            if not isinstance(rows, list) or any(
                not isinstance(row, dict) or row.get(field_name) != arguments[key]
                or not isinstance(row.get("returnNo"), str) or not row["returnNo"].strip() for row in rows
            ):
                raise AppError(502, "return_number_mismatch", "退件结果缺少单号或与查询条件不符，请核对后重试")
        if evidence and tool.business_system == "WMS":
            rows = data.get("rows", [])
            unique = len(rows) == 1 and not data.get("has_more") and rows[0].get(field) == number and rows[0].get("ownerId")
            if unique and tool.name == "wms_query_returns":
                owner_id = str(rows[0]["ownerId"])
                unique = (data.get("total") == 1 and data.get("current") == 1 and owner_id.isascii()
                          and owner_id.isdecimal() and len(owner_id) <= 19 and int(owner_id) > 0)
            if unique:
                await session_storage(request).set(evidence, str(rows[0]["ownerId"]), ex=1800)
            elif tool.name != "wms_query_returns":
                await session_storage(request).delete(evidence)
        raw = encoded(data)
        details.update(status="succeeded", result_bytes=len(raw))
        if "rows" in data or "groups" in data:
            details["returned"] = len(data.get("rows", data.get("groups")))
        return dict(content=[dict(type="text", text=raw.decode())], structuredContent=data, isError=False)
    except (AppError, TimeoutError) as exc:
        error = exc if isinstance(exc, AppError) else AppError(504, "business_api_timeout", "业务API查询超时，不自动重试")
        if employee_token and error.code in {"business_api_identity_mismatch", "business_authorization_identity_mismatch",
                "business_api_denied", "business_api_rejected"}:
            # 工具本身无权调用不等于登录失效。仅在原员工身份也被拒绝时暂停。
            try:
                await check_identity(request, employee_token, scope)
            except AppError as check:
                if check.status_code == 403:
                    await pause_rejected(request, actor, scope, employee_token)
        details.update(status="timeout" if error.status_code == 504 else "rejected" if error.status_code < 500 else "failed",
                       error_code=error.code)
        if agent_run or error.code in {"permission_denied", "resource_access_denied"}:
            raise error
        return dict(content=[dict(type="text", text=error.message)], isError=True)
    finally:
        details["elapsed_ms"] = int((time.monotonic() - started) * 1000)
        with anyio.CancelScope(shield=True):
            await audit_action(db, request, actor, "agent:tool:call" if agent_run else "business:tool:call",
                agent_run or int(actor.id), details)
            await db.commit()


ResourceId = Annotated[str, Field(pattern=r"^[1-9][0-9]{0,18}$", max_length=19)]


class BusinessBinding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: ResourceId

    @model_validator(mode="after")
    def check_ids(self):
        if int(self.id) >= 2**63:
            raise ValueError("业务账号ID超出范围")
        return self


class ScopeInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    version: int = Field(ge=0)
    source_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    binding: BusinessBinding | None
    confirmed: Literal[True]


async def target_principal(request, user_id):
    cookie = request.cookies.get(session_cookie_name(request.app.state.settings.environment), "")
    target = await request.app.state.internal_client.get_mcp_principal(SecretStr(cookie), user_id)
    if target.id != str(user_id):
        raise AppError(503, "business_identity_mismatch", "业务绑定目标身份复核失败")
    return target


def stored_binding(row):
    if not row or not row["business_user_id"]:
        return None
    return dict(id=str(row["business_user_id"]))


async def effective_scope(db, settings, actor, resolve=True):
    """中台管理员不获得业务权限特权，权限失效保留绑定身份以便管理员处理"""
    _, digest = source_settings(settings)
    row = (await db.execute(sa.select(business_scope).where(common_filter(business_scope),
        business_scope.c.id == int(actor.id)))).mappings().one_or_none()
    await db.rollback()
    changed = bool(row and row["source_digest"] != digest)
    binding = stored_binding(row)
    result = dict(user_id=actor.id, all_resources=False, owners_all=False, warehouses_all=False,
        source_digest=digest, source_changed=changed, binding=binding, business_user=None,
        business_admin=False, binding_error=None, owners=[], warehouses=[], version=row["lock_version"] if row else 0)
    if changed:
        result["binding_error"] = "业务库来源已变化，请管理员重新核对并绑定"
    elif binding and resolve:
        try:
            result.update(await user_scope(settings, binding, digest))
        except AppError as error:
            if error.status_code != 403:
                raise
            result["binding_error"] = error.message
    result.pop("business_tenant_id", None)
    return result


@router.get("/scope", summary="查看本人绑定业务账号和实时业务权限，超管也必须绑定")
async def own_scope(actor: Actor, db: Database, request: Request):
    return await effective_scope(db, request.app.state.settings, actor)


@router.get("/resources", summary="旧直查业务目录入口已停用，请通过业务系统MCP查询")
async def resources(actor: Actor, db: Database, request: Request,
    kind: Annotated[Literal["owner", "warehouse"], Query()],
    page: Annotated[int, Query(ge=1, le=100000)] = 1,
    query: Annotated[str, Query(max_length=100)] = ""):
    raise AppError(410, "business_query_moved", "业务目录请通过业务系统MCP查询，中台不再直接读取业务数据")


@router.get("/accounts", summary="超管按账号或昵称前缀查找有效业务账号，仅返回绑定所需身份")
async def accounts(actor: Actor, request: Request,
    page: Annotated[int, Query(ge=1, le=100000)] = 1,
    query: Annotated[str, Query(max_length=100)] = ""):
    require_capability(actor,"business:identity:manage")
    return await account_page(request.app.state.settings, page, query)


@router.get("/accounts/{account_id}/scope", summary="超管预览所选业务用户的实时货主和仓库权限")
async def account_scope(account_id: PathId, actor: Actor, request: Request):
    require_capability(actor,"business:identity:manage")
    _, digest = source_settings(request.app.state.settings)
    result = await user_scope(request.app.state.settings, dict(id=str(account_id)), digest)
    result.pop("business_tenant_id", None)
    return dict(**result, source_digest=digest)


@router.get("/bindings", summary="超管批量读取当前用户列表的业务账号绑定，不逐个解析权限")
async def bindings(actor: Actor, db: Database, request: Request,
    user_ids: Annotated[list[ResourceId], Query(min_length=1, max_length=100)]):
    require_capability(actor,"business:identity:manage")
    if any(int(value) >= 2**63 for value in user_ids):
        raise AppError(422, "business_user_id_invalid", "中台用户ID超出范围")
    cookie = request.cookies.get(session_cookie_name(request.app.state.settings.environment), "")
    await request.app.state.internal_client.check_mcp_binding_users(SecretStr(cookie), [int(value) for value in user_ids])
    _, digest = source_settings(request.app.state.settings)
    rows = (await db.execute(sa.select(business_scope).where(common_filter(business_scope),
        business_scope.c.id.in_([int(value) for value in user_ids])))).mappings().all()
    await db.rollback()
    selected = {str(row["id"]): row for row in rows if row["business_user_id"]}
    account_ids = {row["business_user_id"] for row in selected.values() if row["source_digest"] == digest}
    accounts_by_id = await account_summaries(request.app.state.settings, account_ids, digest)
    items = []
    for user_id in dict.fromkeys(user_ids):
        row = selected.get(user_id)
        account = (accounts_by_id.get(str(row["business_user_id"]))
            if row and row["source_digest"] == digest else None)
        items.append(dict(user_id=user_id,
            account={key: account[key] for key in ("id", "username", "display_name", "status")} if account else
                dict(id=str(row["business_user_id"]), username="", display_name="", status=1) if row else None,
            unavailable=bool(row and (not account or not account["active"]))))
    return dict(items=items)


@router.get("/users/{user_id}/scope", summary="超管查看任意有效中台用户的业务账号绑定及权限")
async def user_binding(user_id: PathId, actor: Actor, db: Database, request: Request):
    require_capability(actor,"business:identity:manage")
    target = await target_principal(request, user_id)
    return await effective_scope(db, request.app.state.settings, target)


@router.post("/users/{user_id}/scope", summary="超管绑定或解绑业务账号，含中台超管本人，禁止手工扩大业务权限")
async def save_scope(user_id: PathId, body: ScopeInput, actor: Actor, db: Database, request: Request):
    require_capability(actor,"business:identity:manage")
    await target_principal(request, user_id)
    _, digest = source_settings(request.app.state.settings)
    if body.source_digest != digest:
        raise AppError(409, "business_source_changed", "业务库来源已变化，请重新打开绑定窗口")
    binding = body.binding.model_dump() if body.binding else None
    resolved = None
    if binding:
        resolved = await user_scope(request.app.state.settings, binding, digest)
    row = (await db.execute(sa.select(business_scope).where(common_filter(business_scope),
        business_scope.c.id == user_id).with_for_update())).mappings().one_or_none()
    if body.version != (row["lock_version"] if row else 0):
        raise AppError(409, "business_scope_changed", "用户业务绑定已变化，请重新打开窗口")
    await clear_credential(db, user_id)
    values = dict(source_digest=digest, owners=None, warehouses=None,
        business_user_id=int(binding["id"]) if binding else 0,
        business_tenant_id=resolved["business_tenant_id"] if resolved else 0,
        business_system="AMS" if binding else "")
    if row:
        await db.execute(business_scope.update().where(common_filter(business_scope), business_scope.c.id == user_id)
            .values(**values, **modification(actor)))
    else:
        await db.execute(business_scope.insert().values(id=user_id, **values, lock_version=1, **author(actor)))
    await audit_action(db, request, actor, "business:identity:replace", user_id,
        dict(previous_binding=stored_binding(row), binding=binding, source_digest=digest, identity_confirmed=True))
    await db.commit()
    return dict(version=body.version + 1)


class BusinessRpcInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    jsonrpc: Literal["2.0"]
    id: str | int | None = None
    method: str = Field(min_length=1, max_length=100)
    params: dict = Field(default_factory=dict)


@router.post("/mcp", summary="业务API适配MCP：配置发现工具，经本人已授权Token调用测试系统")
@router.post("/mcp/{business_system}", summary="按AMS、WMS、OMS限定业务工具发现与调用范围")
async def business_rpc(body: BusinessRpcInput, actor: Actor, db: Database, request: Request,
    business_system: Literal["ams", "wms", "oms"] | None = None):
    if len(encoded(body.model_dump())) > 32768:
        raise AppError(413, "mcp_request_too_large", "MCP请求不得超过32KiB")
    if body.method == "notifications/initialized" and body.id is None:
        return Response(status_code=202)
    if body.id is None:
        raise AppError(422, "mcp_request_invalid", "MCP请求必须提供调用ID")
    if body.method == "initialize":
        version = body.params.get("protocolVersion")
        if version not in ("2025-11-25", "2025-06-18"):
            return dict(jsonrpc="2.0", id=body.id, error=dict(code=-32602, message="不支持的MCP协议版本"))
        result = dict(protocolVersion=version, capabilities=dict(tools={}),
            serverInfo=dict(name=f"blm-{business_system}-api" if business_system else "blm-business-api", version="1.0.0"))
    elif body.method == "tools/list":
        result = dict(tools=[dict(name=item.name, title=item.title, description=item.description, inputSchema=item.inputSchema,
            _meta=dict(business_system=item.business_system, server_name=f"{item.business_system} 业务查询服务"),
            annotations=dict(readOnlyHint=True, destructiveHint=False)) for item in await active_api_tools(db, request.app.state.settings)
            if (business_system is None or item.business_system.lower() == business_system)
            and capable(actor, "tool:"+item.name+":call")
            and capable(actor, "credential:use")
            and resource_allowed(actor,"connector", {"AMS":1,"WMS":2,"OMS":3}[item.business_system],
                "use_credential",environment_id(request.app.state.settings))])
    elif body.method == "tools/call":
        name, arguments = body.params.get("name"), body.params.get("arguments", {})
        tool = next((item for item in await active_api_tools(db, request.app.state.settings) if item.name == name), None)
        if (not tool or business_system is not None and tool.business_system.lower() != business_system
            or set(body.params) - {"name", "arguments"}):
            return dict(jsonrpc="2.0", id=body.id, error=dict(code=-32602, message="业务工具或参数无效"))
        result = await execute_business_tool(request, db, actor, tool, arguments)
    else:
        return dict(jsonrpc="2.0", id=body.id, error=dict(code=-32601, message="不支持的MCP方法"))
    return dict(jsonrpc="2.0", id=body.id, result=result)
