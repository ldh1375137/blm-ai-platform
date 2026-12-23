"""固定地址的Streamable HTTP客户端，不重试、不跟随跳转、不执行服务器反向请求"""

import asyncio
from contextlib import asynccontextmanager
import hashlib
import json
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from blm_ai_platform.mcp_gateway.schemas import encoded
from blm_ai_platform.shared.errors import AppError


def endpoint_headers(settings, server):
    try:
        parsed = urlsplit(server["endpoint"])
        parsed.port
    except ValueError:
        raise AppError(422, "mcp_endpoint_denied", "服务地址格式无效") from None
    origin = f"{parsed.scheme}://{parsed.netloc}"
    if (any(ord(char) <= 32 for char in server["endpoint"]) or parsed.scheme not in {"https", "http"} or not parsed.hostname or parsed.username or parsed.password or
            parsed.query or parsed.fragment or origin not in settings.mcp_allowed_origins or
            (settings.environment == "production" and parsed.scheme != "https")):
        raise AppError(422, "mcp_endpoint_denied", "服务地址必须在运维配置的固定Origin白名单中，生产要求HTTPS")
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    ref = server["credential_ref"]
    if ref:
        secret = settings.mcp_server_tokens.get(ref)
        if secret is None:
            raise AppError(503, "mcp_credential_unconfigured", "MCP服务凭据引用尚未配置")
        headers["Authorization"] = "Bearer " + secret.get_secret_value()
    return headers


def digest(server, snapshot):
    return hashlib.sha256(encoded([server["endpoint"], server["credential_ref"], server["environment"], snapshot])).hexdigest()


async def rpc(client, endpoint, headers, method, params=None, *, notification=False):
    key = uuid4().hex
    body = dict(jsonrpc="2.0", method=method)
    if params is not None:
        body["params"] = params
    if not notification:
        body["id"] = key
    try:
        async with client.stream("POST", endpoint, headers=headers, json=body, follow_redirects=False) as response:
            if notification and response.status_code == 202:
                return {}, None
            if response.status_code != 200:
                raise AppError(502, "mcp_upstream_rejected", "MCP服务未接受请求；不会自动重试")
            media = response.headers.get("content-type", "").split(";")[0].strip().lower()
            total, buffer, event = 0, "", []

            def decode(raw):
                try:
                    value = json.loads(raw)
                    encoded(value)
                except (ValueError, UnicodeError, RecursionError, AppError):
                    raise AppError(502, "mcp_contract_error", "MCP响应不是有效JSON") from None
                if not isinstance(value, dict) or value.get("jsonrpc") != "2.0":
                    raise AppError(502, "mcp_contract_error", "MCP响应协议不匹配")
                if value.get("id") == key:
                    if "error" in value or not isinstance(value.get("result"), dict):
                        raise AppError(502, "mcp_upstream_error", "MCP远端返回协议错误")
                    return value["result"]
                if "id" in value or not isinstance(value.get("method"), str) or not value["method"].startswith("notifications/"):
                    raise AppError(502, "mcp_contract_error", "MCP返回不支持的服务器请求或不匹配的响应")
                return None

            if media == "application/json":
                raw = bytearray()
                async for chunk in response.aiter_bytes():
                    raw.extend(chunk)
                    if len(raw) > 262144:
                        raise AppError(502, "mcp_result_too_large", "MCP响应超过大小限制")
                result = decode(bytes(raw))
                if result is None:
                    raise AppError(502, "mcp_contract_error", "MCP未返回对应请求结果")
                return result, response.headers.get("mcp-session-id")
            if media != "text/event-stream":
                raise AppError(502, "mcp_contract_error", "MCP服务须返回JSON或SSE")
            previous_cr = False
            async for chunk in response.aiter_text():
                if not chunk:
                    continue
                total += len(chunk.encode("utf-8"))
                if total > 262144:
                    raise AppError(502, "mcp_result_too_large", "MCP响应超过大小限制")
                if previous_cr and chunk.startswith("\n"):
                    chunk = chunk[1:]
                previous_cr = chunk.endswith("\r")
                buffer += chunk.replace("\r\n", "\n").replace("\r", "\n")
                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    line = line.rstrip("\r")
                    if line.startswith("data:"):
                        event.append(line[5:].lstrip(" "))
                    elif not line and event:
                        result = decode("\n".join(event))
                        event = []
                        if result is not None:
                            return result, response.headers.get("mcp-session-id")
            raise AppError(502, "mcp_contract_error", "MCP流在对应结果返回前结束")
    except (httpx.TimeoutException, TimeoutError):
        raise AppError(504, "mcp_timeout", "MCP调用超时，执行状态可能未知，不自动重试") from None
    except httpx.RequestError:
        raise AppError(502, "mcp_unavailable", "无法连接MCP服务，不自动重试") from None


@asynccontextmanager
async def connection(client, settings, server):
    headers = endpoint_headers(settings, server)
    async with asyncio.timeout(20):
        result, session_id = await rpc(client, server["endpoint"], headers, "initialize", dict(
            protocolVersion="2025-11-25", capabilities={}, clientInfo=dict(name="blm-ai-platform", version="0.1.0")))
        if (not isinstance(result.get("protocolVersion"), str) or result["protocolVersion"] not in {"2025-11-25", "2025-06-18"} or
                not isinstance(result.get("capabilities"), dict) or not isinstance(result["capabilities"].get("tools"), dict)):
            raise AppError(502, "mcp_protocol_unsupported", "MCP服务版本或工具能力不受支持")
        headers["MCP-Protocol-Version"] = result["protocolVersion"]
        if session_id:
            if len(session_id) > 256 or not session_id.isascii() or not all(33 <= ord(char) <= 126 for char in session_id):
                raise AppError(502, "mcp_contract_error", "MCP会话标识无效")
            headers["Mcp-Session-Id"] = session_id
        try:
            await rpc(client, server["endpoint"], headers, "notifications/initialized", notification=True)
            yield headers
        finally:
            # 会话资源尽力清理，失败不覆盖业务结果，也不重放工具
            if session_id:
                try:
                    async with asyncio.timeout(2):
                        await client.delete(server["endpoint"], headers=headers, follow_redirects=False)
                except (httpx.RequestError, TimeoutError):
                    pass


async def discover(client, server, headers):
    tools, cursor, seen = [], None, set()
    for _ in range(10):
        result, _ = await rpc(client, server["endpoint"], headers, "tools/list", dict(cursor=cursor) if cursor else {})
        items = result.get("tools")
        if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
            raise AppError(502, "mcp_contract_error", "MCP工具列表无效")
        for item in items:
            name = item.get("name")
            if not isinstance(name, str) or not name or len(name) > 128 or name in seen:
                raise AppError(502, "mcp_contract_error", "MCP工具名称重复或无效")
            seen.add(name)
            tools.append({key: item[key] for key in ("name", "description", "inputSchema", "outputSchema", "annotations") if key in item})
        if len(tools) > 100 or len(encoded(tools)) > 262144:
            raise AppError(502, "mcp_result_too_large", "单服务最多发现100个工具，快照最多256KiB")
        cursor = result.get("nextCursor")
        if cursor is None:
            return tools
        if not isinstance(cursor, str) or not cursor or len(cursor) > 1000:
            raise AppError(502, "mcp_contract_error", "MCP分页游标无效")
    raise AppError(502, "mcp_result_too_large", "MCP发现超过分页限制")
