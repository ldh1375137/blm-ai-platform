"""固定内部接口的受认证 HTTP 调用"""

import asyncio

import httpx
from pydantic import BaseModel, ValidationError

from blm_ai_platform.shared.context import request_context
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.service_auth import issue_service_token
from blm_ai_platform.shared.settings import ServiceName, ServiceSettings


class ServiceInfo(BaseModel):
    """基础内部诊断只返回服务名和版本，不返回配置或员工信息"""

    service: ServiceName
    version: str


class InternalServiceClient:
    """共用连接池，只访问配置内的目标和固定版本化接口"""

    def __init__(self, settings: ServiceSettings, client: httpx.AsyncClient) -> None:
        self.settings = settings
        self.client = client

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
