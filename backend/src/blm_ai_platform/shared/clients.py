"""固定内部接口的受认证 HTTP 调用"""

import asyncio
import json
from uuid import uuid4

import httpx
from pydantic import BaseModel, SecretStr, TypeAdapter, ValidationError

from blm_ai_platform.shared.context import request_context
from blm_ai_platform.shared.browser_auth import BrowserPrincipal, session_cookie_name
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.service_auth import issue_service_token
from blm_ai_platform.shared.settings import ServiceName, ServiceSettings


class ServiceInfo(BaseModel):
    """基础内部诊断只返回服务名和版本，不返回配置或员工信息"""

    service: ServiceName
    version: str


class KeyOwnerInfo(BaseModel):
    user_id: str
    username: str
    display_name: str
    status: int
    department_name: str


class InternalServiceClient:
    """共用连接池，只访问配置内的目标和固定版本化接口"""

    def __init__(self, settings: ServiceSettings, client: httpx.AsyncClient) -> None:
        self.settings = settings
        self.client = client

    async def business_request(self, target, path, scope, body, *, timeout):
        """业务 MCP 内部调用只使用固定目标，失败不重试，不转发浏览器请求头。"""
        token = issue_service_token(self.settings, target, frozenset({scope}))
        headers = {"Authorization": f"Bearer {token}", "Cookie": ""}
        context = request_context.get()
        if context:
            headers.update({"X-Request-ID": context.request_id, "X-Trace-ID": context.trace_id})
        url = str(self.settings.internal_targets[target].url).rstrip("/") + path
        try:
            async with asyncio.timeout(timeout):
                async with self.client.stream("POST", url, headers=headers, json=body, timeout=timeout,
                        follow_redirects=False) as response:
                    raw = bytearray()
                    async for chunk in response.aiter_bytes():
                        raw.extend(chunk)
                        if len(raw) > 1048576:
                            raise AppError(502, "business_tool_result_too_large", "业务 MCP 响应超过限制")
            data = json.loads(raw)
            if response.status_code == 200 and isinstance(data, dict):
                return data
            if 400 <= response.status_code < 600 and isinstance(data, dict):
                error = data.get("error")
                if isinstance(error, dict) and isinstance(error.get("code"), str) and isinstance(error.get("message"), str):
                    raise AppError(response.status_code, error["code"], error["message"])
        except (TimeoutError, httpx.TimeoutException):
            raise AppError(504, "business_api_timeout", "业务 MCP 请求超时，不自动重试") from None
        except httpx.RequestError:
            raise AppError(503, "business_mcp_unavailable", "业务 MCP 服务暂不可用，不自动重试") from None
        except (ValueError, RecursionError):
            pass
        raise AppError(502, "business_api_response_invalid", "业务 MCP 返回格式异常")

    async def agent_request(self, target, path, scope, body, *, timeout=35):
        token = issue_service_token(self.settings, target, frozenset({scope}))
        headers = {"Authorization": f"Bearer {token}"}
        context = request_context.get()
        if context:
            headers.update({"X-Request-ID": context.request_id, "X-Trace-ID": context.trace_id})
        url = str(self.settings.internal_targets[target].url).rstrip("/") + path
        try:
            response = await self.client.post(url, headers=headers, json=body, timeout=timeout, follow_redirects=False)
        except (httpx.RequestError, TimeoutError):
            raise AppError(503, "agent_service_unavailable", "Agent内部执行服务暂不可用，已记录的调用不盲目重试") from None
        if response.status_code != 200:
            try:
                code = response.json()["error"]["code"]
            except (ValueError, KeyError, TypeError):
                code = "agent_service_rejected"
            raise AppError(response.status_code if 400 <= response.status_code < 600 else 502,
                code, "Agent执行边界拒绝请求，请查看任务状态与核验记录")
        return response.json()

    async def agent_tool(self, body):
        return await self.agent_request("mcp-gateway", "/internal/v1/mcp/business/agent-tool", "agent:tools", body)

    async def agent_principal(self, body):
        value = await self.agent_request("platform-gateway", "/internal/v1/agents/principal", "agent:principal:inspect", body)
        return BrowserPrincipal.model_validate(value)

    async def get_service_info(self, target: ServiceName) -> ServiceInfo:
        """内部诊断有总超时，不自动重试或跟随重定向"""
        token = issue_service_token(self.settings, target, frozenset({"service:inspect"}))
        headers = {"Authorization": f"Bearer {token}"}
        context = request_context.get()
        if context:
            headers.update({"X-Request-ID": context.request_id, "X-Trace-ID": context.trace_id})
        url = str(self.settings.internal_targets[target].url).rstrip("/") + "/internal/v1/service-info"
        try:
            async with asyncio.timeout(self.settings.internal_timeout_seconds):
                response = await self.client.get(url, headers=headers, follow_redirects=False)
        except (httpx.RequestError, TimeoutError):
            raise AppError(503, "internal_service_unavailable", "内部服务暂时不可用") from None
        if response.status_code != 200:
            raise AppError(502, "internal_service_rejected", "内部服务未成功处理请求")
        try:
            result = ServiceInfo.model_validate_json(response.content)
        except ValidationError:
            raise AppError(502, "invalid_internal_response", "内部服务返回格式异常") from None
        if result.service != target:
            raise AppError(502, "invalid_internal_response", "内部服务返回标识不一致")
        return result

    async def get_browser_principal(self, session_cookie: SecretStr, user_id: int | None = None) -> BrowserPrincipal:
        """只向认证服务转交会话引用，复核账号状态；不转交客户端身份头"""
        target = "auth-service"
        token = issue_service_token(self.settings, target, frozenset({"auth:session:inspect"}))
        headers = {
            "Authorization": f"Bearer {token}",
            "Cookie": f"{session_cookie_name(self.settings.environment)}={session_cookie.get_secret_value()}",
        }
        context = request_context.get()
        if context:
            headers.update({"X-Request-ID": context.request_id, "X-Trace-ID": context.trace_id})
        url = str(self.settings.internal_targets[target].url).rstrip("/") + "/internal/v1/auth/session"
        if user_id is not None:
            url += f"/users/{user_id}"
        try:
            async with asyncio.timeout(self.settings.internal_timeout_seconds):
                response = await self.client.get(url, headers=headers, follow_redirects=False)
        except (httpx.RequestError, TimeoutError):
            raise AppError(503, "identity_service_unavailable", "身份服务暂时不可用") from None
        if response.status_code == 401:
            try:
                code = response.json().get("error", {}).get("code")
            except (ValueError, AttributeError):
                code = None
            if code == "login_required":
                raise AppError(401, "login_required", "请先登录或重新登录")
        if response.status_code == 403:
            raise AppError(403,"permission_denied","没有复核目标人员的权限或管理范围")
        if response.status_code == 503:
            raise AppError(503, "identity_service_unavailable", "身份服务暂时不可用")
        if response.status_code == 409 and user_id is not None:
            raise AppError(409, "applicant_unavailable", "申请人已停用或不存在，不能批准")
        if response.status_code != 200:
            raise AppError(502, "identity_service_rejected", "身份服务未成功处理请求")
        try:
            return BrowserPrincipal.model_validate_json(response.content)
        except ValidationError:
            raise AppError(502, "invalid_identity_response", "身份服务返回格式异常") from None

    async def get_key_principal(self, user_id: int) -> BrowserPrincipal:
        """仅平台已验证Key后使用，认证服务不可达时拒绝调用，不缓存旧身份"""
        target = "auth-service"
        token = issue_service_token(self.settings, target, frozenset({"auth:principal:inspect"}))
        url = str(self.settings.internal_targets[target].url).rstrip("/") + f"/internal/v1/auth/users/{user_id}"
        headers = {"Authorization": f"Bearer {token}"}
        context = request_context.get()
        if context:
            headers.update({"X-Request-ID": context.request_id, "X-Trace-ID": context.trace_id})
        try:
            async with asyncio.timeout(self.settings.internal_timeout_seconds):
                response = await self.client.get(url, headers=headers, follow_redirects=False)
        except (httpx.RequestError, TimeoutError):
            raise AppError(503, "identity_service_unavailable", "身份服务暂时不可用") from None
        if response.status_code == 401:
            raise AppError(401, "principal_unavailable", "员工账号不可用")
        if response.status_code != 200:
            raise AppError(503, "identity_service_unavailable", "无法复核员工当前状态")
        try:
            principal = BrowserPrincipal.model_validate_json(response.content)
        except ValidationError:
            raise AppError(502, "invalid_identity_response", "身份服务返回格式异常") from None
        if principal.id != str(user_id):
            raise AppError(502, "invalid_identity_response", "身份服务返回主体不一致")
        return principal

    async def consume_key_reveal(self, session_cookie: SecretStr, proof: str, user_id: int) -> None:
        """一次性消费飞书扫码凭证，认证服务同时复核浏览器会话与员工ID"""
        target = "auth-service"
        token = issue_service_token(self.settings, target, frozenset({"auth:session:inspect"}))
        headers = {"Authorization": f"Bearer {token}",
                   "Cookie": f"{session_cookie_name(self.settings.environment)}={session_cookie.get_secret_value()}"}
        context = request_context.get()
        if context:
            headers.update({"X-Request-ID": context.request_id, "X-Trace-ID": context.trace_id})
        url = str(self.settings.internal_targets[target].url).rstrip("/") + "/internal/v1/auth/session/key-reveal"
        try:
            async with asyncio.timeout(self.settings.internal_timeout_seconds):
                response = await self.client.post(url, headers=headers, json={"proof": proof, "user_id": user_id},
                                                  follow_redirects=False)
        except (httpx.RequestError, TimeoutError):
            raise AppError(503, "identity_service_unavailable", "身份服务暂时不可用") from None
        if response.status_code != 204:
            raise AppError(403, "key_reveal_verification_required", "飞书扫码验证已失效，请重新扫码")

    async def get_key_owners(self, session_cookie: SecretStr, user_ids: list[int]) -> list[KeyOwnerInfo]:
        """批量读取当前页员工信息，平台不直接访问认证表"""
        target = "auth-service"
        token = issue_service_token(self.settings, target, frozenset({"auth:session:inspect"}))
        headers = {"Authorization": f"Bearer {token}",
                   "Cookie": f"{session_cookie_name(self.settings.environment)}={session_cookie.get_secret_value()}"}
        url = str(self.settings.internal_targets[target].url).rstrip("/") + "/internal/v1/auth/session/key-owners"
        try:
            async with asyncio.timeout(self.settings.internal_timeout_seconds):
                response = await self.client.post(url, headers=headers, json={"user_ids": user_ids},
                                                  follow_redirects=False)
        except (httpx.RequestError, TimeoutError):
            raise AppError(503, "identity_service_unavailable", "员工资料服务暂时不可用") from None
        if response.status_code != 200:
            raise AppError(503, "identity_service_unavailable", "无法读取员工密钥所属人资料")
        try:
            return TypeAdapter(list[KeyOwnerInfo]).validate_json(response.content)
        except ValidationError:
            raise AppError(502, "invalid_identity_response", "员工资料服务返回格式异常") from None

    async def get_budget_subjects(self, session_cookie: SecretStr, user_ids: list[int],
                                  department_ids: list[int]) -> dict[str, dict[str, str]]:
        """批量读取预算当前页主体名称，保留认证服务的目录边界"""
        target = "auth-service"
        token = issue_service_token(self.settings, target, frozenset({"auth:session:inspect"}))
        headers = {"Authorization": f"Bearer {token}",
                   "Cookie": f"{session_cookie_name(self.settings.environment)}={session_cookie.get_secret_value()}"}
        url = str(self.settings.internal_targets[target].url).rstrip("/") + "/internal/v1/auth/session/budget-subjects"
        try:
            async with asyncio.timeout(self.settings.internal_timeout_seconds):
                response = await self.client.post(url, headers=headers,
                    json={"user_ids": user_ids, "department_ids": department_ids}, follow_redirects=False)
        except (httpx.RequestError, TimeoutError):
            raise AppError(503, "identity_service_unavailable", "预算主体资料服务暂时不可用") from None
        if response.status_code != 200:
            raise AppError(503, "identity_service_unavailable", "无法读取预算主体名称")
        try:
            return TypeAdapter(dict[str, dict[str, str]]).validate_json(response.content)
        except ValidationError:
            raise AppError(502, "invalid_identity_response", "预算主体资料服务返回格式异常") from None


    async def get_usage_user_names(self, session_cookie: SecretStr, user_ids: list[int]) -> dict[str, str]:
        """按当前浏览器身份批量读取用量员工名称，不扩大员工目录可见范围"""
        target = "auth-service"
        token = issue_service_token(self.settings, target, frozenset({"auth:session:inspect"}))
        headers = {"Authorization": f"Bearer {token}",
                   "Cookie": f"{session_cookie_name(self.settings.environment)}={session_cookie.get_secret_value()}"}
        url = str(self.settings.internal_targets[target].url).rstrip("/") + "/internal/v1/auth/session/usage-user-names"
        try:
            async with asyncio.timeout(self.settings.internal_timeout_seconds):
                response = await self.client.post(url, headers=headers, json={"user_ids": user_ids},
                                                  follow_redirects=False)
        except (httpx.RequestError, TimeoutError):
            raise AppError(503, "identity_service_unavailable", "员工资料服务暂时不可用") from None
        if response.status_code != 200:
            raise AppError(503, "identity_service_unavailable", "无法读取用量员工名称")
        try:
            return TypeAdapter(dict[str, str]).validate_json(response.content)
        except ValidationError:
            raise AppError(502, "invalid_identity_response", "员工资料服务返回格式异常") from None

    async def get_mcp_principal(self, session_cookie: SecretStr, user_id: int | None = None) -> BrowserPrincipal:
        """MCP执行边界经平台重新复核浏览器身份，不接受外部身份字段"""
        token = issue_service_token(self.settings, "platform-gateway", frozenset({"mcp:principal:inspect"}))
        url = str(self.settings.internal_targets["platform-gateway"].url).rstrip("/") + "/internal/v1/mcp/principal"
        if user_id is not None:
            url += f"/users/{user_id}"
        headers = {"Authorization": f"Bearer {token}",
                   "Cookie": f"{session_cookie_name(self.settings.environment)}={session_cookie.get_secret_value()}"}
        context = request_context.get()
        if context:
            headers.update({"X-Request-ID": context.request_id, "X-Trace-ID": context.trace_id})
        try:
            async with asyncio.timeout(self.settings.internal_timeout_seconds):
                response = await self.client.get(url, headers=headers, follow_redirects=False)
        except (httpx.RequestError, TimeoutError):
            raise AppError(503, "identity_service_unavailable", "工具执行前无法复核身份") from None
        if response.status_code == 401:
            raise AppError(401, "login_required", "当前会话失效，请重新登录")
        if response.status_code != 200:
            raise AppError(503, "identity_service_unavailable", "工具执行前身份复核失败")
        try:
            return BrowserPrincipal.model_validate_json(response.content)
        except ValidationError:
            raise AppError(502, "invalid_identity_response", "主体复核返回格式异常") from None

    async def check_mcp_binding_users(self, session_cookie: SecretStr, user_ids: list[int]) -> None:
        """通过平台校验绑定列表人员范围，不签发可执行主体或放宽账号状态要求"""
        target = "platform-gateway"
        token = issue_service_token(self.settings, target, frozenset({"mcp:principal:inspect"}))
        url = str(self.settings.internal_targets[target].url).rstrip("/") + "/internal/v1/mcp/binding-users/check"
        headers = {"Authorization": f"Bearer {token}",
                   "Cookie": f"{session_cookie_name(self.settings.environment)}={session_cookie.get_secret_value()}"}
        context = request_context.get()
        if context:
            headers.update({"X-Request-ID": context.request_id, "X-Trace-ID": context.trace_id})
        try:
            async with asyncio.timeout(self.settings.internal_timeout_seconds):
                response = await self.client.post(url, headers=headers, json={"user_ids": user_ids}, follow_redirects=False)
        except (httpx.RequestError, TimeoutError):
            raise AppError(503, "identity_service_unavailable", "绑定列表人员范围暂时无法复核") from None
        if response.status_code == 401:
            raise AppError(401, "login_required", "当前会话失效，请重新登录")
        if response.status_code == 403:
            raise AppError(403, "binding_user_scope_denied", "没有查看目标员工业务绑定的权限")
        if response.status_code != 204:
            raise AppError(503, "identity_service_unavailable", "绑定列表人员范围复核失败")

    async def business_mcp(self, session_cookie: SecretStr, method: str, params: dict, *, conversation_id=None, run_id=None) -> dict:
        """从固定受认证MCP地址发现和执行工具，业务API地址及凭据不进入模型上下文"""
        token = issue_service_token(self.settings, "mcp-gateway", frozenset({"mcp:gateway"}))
        url = str(self.settings.internal_targets["mcp-gateway"].url).rstrip("/") + "/internal/v1/mcp/business/mcp"
        request_id = uuid4().hex
        headers = {"Authorization": f"Bearer {token}",
            "Cookie": f"{session_cookie_name(self.settings.environment)}={session_cookie.get_secret_value()}"}
        if conversation_id and run_id:
            headers.update({"X-Chat-Conversation": str(conversation_id), "X-Chat-Run": str(run_id)})
        context = request_context.get()
        if context:
            headers.update({"X-Request-ID": context.request_id, "X-Trace-ID": context.trace_id})
        try:
            async with asyncio.timeout(35):
                async with self.client.stream("POST", url, headers=headers, timeout=35, follow_redirects=False,
                    json=dict(jsonrpc="2.0", id=request_id, method=method, params=params)) as response:
                    if response.status_code == 401:
                        raise AppError(401, "login_required", "当前会话失效，请重新登录")
                    if response.status_code != 200:
                        raise AppError(503, "business_tool_unavailable", "业务工具服务暂不可用")
                    raw = bytearray()
                    async for chunk in response.aiter_bytes():
                        raw.extend(chunk)
                        if len(raw) > 131072:
                            raise AppError(502, "business_tool_result_too_large", "业务工具响应超过限制")
        except (httpx.RequestError, TimeoutError):
            raise AppError(503, "business_tool_unavailable", "业务工具服务暂不可用，不自动重试") from None
        try:
            value = json.loads(raw)
        except (ValueError, RecursionError):
            raise AppError(502, "business_tool_response_invalid", "业务工具响应格式无效") from None
        if (not isinstance(value, dict) or value.get("jsonrpc") != "2.0" or value.get("id") != request_id
            or "error" in value or not isinstance(value.get("result"), dict)):
            raise AppError(502, "business_tool_response_invalid", "业务工具未返回对应调用结果")
        return value["result"]

    async def get_skill_roles(self, session_cookie: SecretStr) -> list[dict]:
        """角色归认证服务管理，平台只获取当前管理员可配置的启用角色"""
        token = issue_service_token(self.settings, "auth-service", frozenset({"auth:session:inspect"}))
        headers = {"Authorization": f"Bearer {token}",
            "Cookie": f"{session_cookie_name(self.settings.environment)}={session_cookie.get_secret_value()}"}
        url = str(self.settings.internal_targets["auth-service"].url).rstrip("/") + "/internal/v1/auth/session/skill-roles"
        try:
            async with asyncio.timeout(self.settings.internal_timeout_seconds):
                response = await self.client.get(url, headers=headers, follow_redirects=False)
        except (httpx.RequestError, TimeoutError):
            raise AppError(503, "identity_service_unavailable", "角色资料服务暂时不可用") from None
        if response.status_code != 200:
            raise AppError(503, "identity_service_unavailable", "无法核对Skill授权角色")
        try:
            roles = response.json()
            if not isinstance(roles, list) or any(not isinstance(item, dict) or not isinstance(item.get("id"), str)
                or not item["id"].isascii() or not item["id"].isdigit() or len(item["id"]) > 19
                or not 0 < int(item["id"]) < 2**63 or not isinstance(item.get("name"), str) for item in roles):
                raise ValueError("角色资料无效")
            return roles
        except ValueError:
            raise AppError(502, "invalid_identity_response", "角色资料格式异常") from None
