"""DeepSeek与千问的固定文本协议适配，不重试、不跟随重定向、不返回上游原始错误"""

import asyncio
from urllib.parse import urlsplit
import re

import httpx
from pydantic import BaseModel, Field, SecretStr, ValidationError

from blm_ai_platform.platform_gateway.schemas import ChatResult, ProviderChatResponse
from blm_ai_platform.shared.errors import AppError


def validate_provider_url(provider: str, value: str) -> str:
    value = value.rstrip("/")
    parsed = urlsplit(value)
    if parsed.scheme != "https" or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("只允许官方HTTPS基础地址")
    if provider == "deepseek" and value == "https://api.deepseek.com":
        return value
    hosts = {"dashscope.aliyuncs.com", "dashscope-intl.aliyuncs.com", "dashscope-us.aliyuncs.com"}
    workspace = re.fullmatch(
        r"[a-zA-Z0-9-]{1,64}\.(cn-beijing|cn-hongkong|ap-southeast-1|ap-northeast-1|us-east-1)\.maas\.aliyuncs\.com",
        parsed.netloc,
    )
    if provider == "qwen" and parsed.path == "/compatible-mode/v1" and (parsed.netloc in hosts or workspace):
        return value
    raise ValueError("地址不在该厂商官方端点白名单中")


class ProviderConnection(BaseModel):
    provider: str
    provider_id: int
    version: int
    base_url: str
    timeout_seconds: int
    api_key: SecretStr = Field(repr=False)


class ModelClient:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client

    async def complete(self, config: ProviderConnection, model: str, prompt: str, max_tokens: int) -> ChatResult:
        return await self.complete_messages(config, model, [{"role": "user", "content": prompt}], max_tokens)

    async def complete_messages(self, config: ProviderConnection, model: str,
                                messages: list[dict[str, str]], max_tokens: int) -> ChatResult:
        """管理员调试与员工文本网关共用厂商协议，不在此处授予模型权限"""
        try:
            validate_provider_url(config.provider, config.base_url)
        except ValueError:
            raise AppError(503, "model_endpoint_invalid", "厂商地址不符合官方端点限制，请更新配置") from None
        body = {
            "model": model, "messages": messages,
            "max_tokens": max_tokens, "stream": False,
        }
        if config.provider == "qwen":
            body["enable_thinking"] = False
        else:
            body["thinking"] = {"type": "disabled"}
        try:
            async with asyncio.timeout(config.timeout_seconds):
                response = await self.client.post(
                    config.base_url + "/chat/completions", json=body,
                    headers={"Authorization": "Bearer " + config.api_key.get_secret_value()},
                    timeout=httpx.Timeout(config.timeout_seconds, connect=5), follow_redirects=False,
                )
        except (httpx.TimeoutException, TimeoutError):
            raise AppError(504, "model_timeout", "模型响应超时，可能已产生费用，请核对后再决定是否重试") from None
        except httpx.RequestError:
            raise AppError(502, "model_unavailable", "暂时无法连接模型厂商") from None
        if response.status_code in {401, 403}:
            raise AppError(502, "model_auth_failed", "厂商鉴权失败，请核对API Key、地域、业务空间及模型权限")
        if response.status_code == 429:
            raise AppError(429, "model_rate_limited", "厂商请求受限，请稍后重试")
        if response.status_code != 200:
            raise AppError(502, "model_rejected", "厂商未成功处理请求，请核对模型权限、余额及参数")
        try:
            result = ProviderChatResponse.model_validate_json(response.content)
        except ValidationError:
            raise AppError(502, "invalid_model_response", "厂商回答或用量格式异常，可能已产生费用") from None
        choice = result.choices[0]
        if not choice.message.content:
            raise AppError(502, "empty_model_response", "厂商未返回最终文本，可能已产生费用")
        return ChatResult(model=result.model, content=choice.message.content,
                          finish_reason=choice.finish_reason, usage=result.usage)
