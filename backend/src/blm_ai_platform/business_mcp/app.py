"""独立业务 MCP，按固定系统路由执行已授权的只读契约。"""

import hashlib
from contextlib import asynccontextmanager
from typing import Annotated, Literal

import httpx
from fastapi import Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from blm_ai_platform.business_mcp.adapter import call_api_tool
from blm_ai_platform.shared.app_factory import create_service_app
from blm_ai_platform.shared.business_contracts import validate_tools
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.service_auth import ServiceClaims, require_service_scope
from blm_ai_platform.shared.tool_schema import encoded

app = create_service_app("business-mcp", description="OMS、WMS、AMS 只读业务 MCP")
foundation_lifespan = app.router.lifespan_context


@asynccontextmanager
async def lifespan(application):
    async with foundation_lifespan(application):
        async with httpx.AsyncClient(trust_env=False, follow_redirects=False,
                limits=httpx.Limits(max_connections=8, max_keepalive_connections=4)) as client:
            application.state.business_http = client
            yield


app.router.lifespan_context = lifespan


class Rpc(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    jsonrpc: Literal["2.0"]
    id: str | int | None = None
    method: str
    params: dict = Field(default_factory=dict, repr=False)


class Delegation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    oms_owner_id: str | None = Field(default=None, pattern=r"^[1-9][0-9]{0,18}$")
    binding_id: str = Field(min_length=1)
    contract_hash: str = Field(pattern="^[0-9a-f]{64}$")
    token: SecretStr = Field(min_length=1, repr=False)
    resources: dict[Literal["owners", "warehouses"], list[dict[str, str]]]


class ToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    name: str = Field(pattern="^[A-Za-z][A-Za-z0-9_]{0,63}$")
    arguments: dict
    delegation: Delegation = Field(alias="_meta")


async def catalog(request, system, name=""):
    data = await request.app.state.internal_client.business_request("mcp-gateway",
        f"/internal/v1/mcp/business/catalog?system={system}&name={name}", "business:catalog:read", {}, timeout=3)
    tools = validate_tools(request.app.state.settings, data.get("tools"))
    return [tool for tool in tools if tool.business_system.lower() == system and (not name or name == tool.name)]


@app.post("/internal/v1/mcp/{system}", summary="仅接收 MCP 网关委派的业务工具请求")
async def rpc(system: Literal["ams", "wms", "oms"], body: Rpc, request: Request,
        claims: Annotated[ServiceClaims, Depends(require_service_scope("business:tools"))]):
    if claims.iss != "mcp-gateway":
        raise AppError(403, "service_scope_denied", "仅 MCP 网关可委派业务查询")
    if body.method == "notifications/initialized" and body.id is None:
        return Response(status_code=202)
    if body.id is None:
        raise AppError(422, "mcp_request_invalid", "MCP 请求必须提供调用 ID")
    if body.method == "initialize":
        version = body.params.get("protocolVersion")
        if version not in ("2025-11-25", "2025-06-18"):
            return dict(jsonrpc="2.0", id=body.id, error=dict(code=-32602, message="不支持的 MCP 协议版本"))
        result = dict(protocolVersion=version, capabilities=dict(tools={}),
            serverInfo=dict(name=f"blm-{system}-api", version="1.0.0"))
    elif body.method == "tools/list":
        result = dict(tools=[dict(name=t.name, title=t.title, description=t.description, inputSchema=t.inputSchema,
            annotations=dict(readOnlyHint=True, destructiveHint=False)) for t in await catalog(request, system)])
    elif body.method == "tools/call":
        try:
            call = ToolCall.model_validate(body.params)
        except ValidationError:
            raise AppError(422, "mcp_request_invalid", "业务工具委派参数无效") from None
        meta = call.delegation
        tools = await catalog(request, system, call.name)
        if not tools or hashlib.sha256(encoded(tools[0].model_dump(mode="json"))).hexdigest() != meta.contract_hash:
            raise AppError(409, "business_tool_changed", "工具已停用或契约已变化，请重新发现工具")
        scope = dict(oms_owner_id=meta.oms_owner_id, binding=dict(id=meta.binding_id), source_changed=False, **meta.resources)
        try:
            data = await call_api_tool(request.app.state.business_http, request.app.state.settings,
                tools[0], call.arguments, scope, meta.token)
        except TimeoutError:
            raise AppError(504, "business_api_timeout", "业务查询超时，不自动重试") from None
        result = dict(content=[dict(type="text", text=encoded(data).decode())], structuredContent=data, isError=False)
    else:
        return dict(jsonrpc="2.0", id=body.id, error=dict(code=-32601, message="不支持的 MCP 方法"))
    return dict(jsonrpc="2.0", id=body.id, result=result)
