"""浏览器MCP统一入口与内部主体复核，平台不直接读写MCP业务表"""

import asyncio
import json
import re
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr

from blm_ai_platform.platform_gateway.admin import require_browser_principal
from blm_ai_platform.shared.browser_auth import BrowserPrincipal, protect_browser_request, session_cookie_name
from blm_ai_platform.shared.context import get_request_context
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.authorization import require_capability
from blm_ai_platform.shared.service_auth import ServiceClaims, issue_service_token, require_service_scope

router = APIRouter(tags=["mcp-entry"])


class BindingUsersInput(BaseModel):
    """绑定列表当前页的中台用户ID"""

    user_ids: list[Annotated[int, Field(gt=0, le=2**63 - 1)]] = Field(min_length=1, max_length=100)


@router.post("/internal/v1/mcp/binding-users/check", status_code=204,
    summary="仅供MCP绑定列表核对人员可见范围，允许查看未激活或停用人员")
async def check_binding_users(body: BindingUsersInput, request: Request,
    claims: Annotated[ServiceClaims, Depends(require_service_scope("mcp:principal:inspect"))]):
    if claims.iss != "mcp-gateway":
        raise AppError(403, "mcp_caller_denied", "仅MCP服务可核对绑定列表人员")
    actor = await require_browser_principal(request)
    require_capability(actor, "business:identity:manage")
    cookie = SecretStr(request.cookies.get(session_cookie_name(request.app.state.settings.environment), ""))
    for offset in range(0, len(body.user_ids), 20):
        user_ids = body.user_ids[offset:offset + 20]
        visible = await request.app.state.internal_client.get_usage_user_names(cookie, user_ids)
        if set(visible) != {str(user_id) for user_id in user_ids}:
            raise AppError(403, "binding_user_scope_denied", "目标员工不存在或不在可见范围")
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.get("/internal/v1/mcp/principal", summary="仅向MCP服务复核当前浏览器身份，不信任客户端主体字段")
async def mcp_principal(request: Request, claims: Annotated[ServiceClaims, Depends(require_service_scope("mcp:principal:inspect"))]):
    if claims.iss != "mcp-gateway":
        raise AppError(403, "mcp_caller_denied", "仅MCP服务可使用工具主体复核接口")
    return await require_browser_principal(request)


@router.get("/internal/v1/mcp/principal/users/{user_id}", summary="MCP以管理员会话复核数据权限绑定目标")
async def mcp_target_principal(user_id: int, request: Request,
    claims: Annotated[ServiceClaims, Depends(require_service_scope("mcp:principal:inspect"))]):
    if claims.iss != "mcp-gateway" or not 0 < user_id < 2**63:
        raise AppError(403, "mcp_caller_denied", "MCP主体复核请求无效")
    actor = await require_browser_principal(request)
    require_capability(actor,"business:identity:manage")
    cookie = request.cookies.get(session_cookie_name(request.app.state.settings.environment), "")
    return await request.app.state.internal_client.get_browser_principal(SecretStr(cookie), user_id)


@router.api_route("/api/v1/mcp/{resource:path}", methods=["GET", "POST"],
    dependencies=[Depends(protect_browser_request)], summary="按固定路由转发MCP管理与手动调用")
async def forward(resource: str, request: Request, actor: Annotated[BrowserPrincipal, Depends(require_browser_principal)]):
    reads = {"servers", "tools", "calls", "audits"}
    writes = r"(?:servers|servers/[1-9][0-9]{0,18}/(?:edit|enable|disable|discover|delete)|tools/[1-9][0-9]{0,18}/(?:publish|disable|call|delete))"
    delete_preview = r"servers/[1-9][0-9]{0,18}/delete-preview"
    builtin_preview = r"builtin/servers/(?:ams|wms|oms)/delete-preview"
    builtin_edit = r"builtin/servers/(?:ams|wms|oms)/edit"
    builtin_delete = r"builtin/servers/(?:ams|wms|oms)(?:/tools/[A-Za-z][A-Za-z0-9_]{0,63})?/delete"
    state_path = r"tools/[1-9][0-9]{0,18}/calls/[0-9a-fA-F-]{36}"
    business_user = r"business/users/[1-9][0-9]{0,18}/scope"
    business_account = r"business/accounts/[1-9][0-9]{0,18}/scope"
    if not (request.method == "GET" and (resource in reads or re.fullmatch(state_path, resource) or re.fullmatch(delete_preview, resource)
                or re.fullmatch(builtin_preview, resource)
                or resource in {"business/resources", "business/scope", "business/accounts", "business/bindings", "business/authorization"}
                or re.fullmatch(business_user, resource) or re.fullmatch(business_account, resource)) or
            request.method == "POST" and (re.fullmatch(writes, resource) or re.fullmatch(builtin_edit, resource)
                or re.fullmatch(builtin_delete, resource) or re.fullmatch(business_user, resource)
                or resource in {"business/mcp", "business/authorization/login", "business/authorization/revoke"}
                or re.fullmatch(r"business/mcp/(ams|wms|oms)", resource))):
        raise AppError(404, "mcp_route_missing", "MCP接口不存在")
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > 32768:
            raise AppError(413, "mcp_request_too_large", "MCP请求不得超过32KiB")
    settings = request.app.state.settings
    token = issue_service_token(settings, "mcp-gateway", frozenset({"mcp:gateway"}))
    context = get_request_context(request)
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json",
        "Cookie": f"{session_cookie_name(settings.environment)}={request.cookies.get(session_cookie_name(settings.environment), '')}",
        "X-Request-ID": context.request_id, "X-Trace-ID": context.trace_id}
    if resource == "business/authorization/login":
        headers["User-Agent"] = request.headers.get("user-agent", "")
    url = str(settings.internal_targets["mcp-gateway"].url).rstrip("/") + "/internal/v1/mcp/" + resource
    try:
        async with asyncio.timeout(30):
            async with request.app.state.internal_client.client.stream(request.method, url, headers=headers,
                content=bytes(raw) if raw else None, params=request.query_params.multi_items(), timeout=30, follow_redirects=False) as response:
                result = bytearray()
                async for chunk in response.aiter_bytes():
                    result.extend(chunk)
                    if len(result) > 1048576:
                        raise AppError(502, "mcp_response_too_large", "MCP内部响应超过限制")
                if (resource == "business/mcp" or re.fullmatch(r"business/mcp/(ams|wms|oms)", resource)) and response.status_code == 202 and not result:
                    return Response(status_code=202, headers={"Cache-Control": "no-store"})
                try:
                    data = json.loads(result)
                except (ValueError, RecursionError):
                    raise AppError(502, "mcp_response_invalid", "MCP内部响应格式无效") from None
                if resource=="servers" and request.method=="POST" and response.status_code==200:
                    auth_url=str(settings.internal_targets["auth-service"].url).rstrip("/")+"/api/v1/permissions/resources/mcp-server"
                    registration=await request.app.state.internal_client.client.post(auth_url,
                        headers={"Cookie":headers["Cookie"],"X-Requested-With":"XMLHttpRequest"},json={"server_id":int(data["id"])},timeout=10)
                    if registration.status_code!=200:
                        raise AppError(409,"resource_registration_pending","服务已保存，权限配置未完成。请在权限中心按服务 ID 补录权限")
                return JSONResponse(data, status_code=response.status_code, headers={"Cache-Control": "no-store"})
    except (httpx.RequestError, TimeoutError):
        raise AppError(503, "mcp_service_unavailable", "MCP服务暂不可用；请先核对调用记录，不自动重试") from None
