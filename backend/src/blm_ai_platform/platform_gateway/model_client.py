"""DeepSeek与千问的固定文本协议适配，不重试、不跟随重定向、不返回上游原始错误"""

import asyncio
from collections.abc import AsyncIterator
import json
import time
from typing import Literal
from urllib.parse import urlsplit
import re

import httpx
import anyio
from pydantic import BaseModel, Field, SecretStr, ValidationError

from blm_ai_platform.platform_gateway.schemas import ChatResult, ProviderChatResponse, TokenUsage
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


class StreamDelta(BaseModel):
    """仅向模型网关提供文本增量、结束原因与最终用量，不透传厂商扩展字段"""

    role: Literal["assistant"] | None = None
    content: str | None = Field(default=None, strict=True)


class StreamChoice(BaseModel):
    index: int = Field(ge=0, le=0, strict=True)
    delta: StreamDelta
    finish_reason: Literal["stop", "length", "content_filter"] | None = None


class ProviderStreamChunk(BaseModel):
    choices: list[StreamChoice] = Field(max_length=1)
    usage: TokenUsage | None = None
    provider_request_id: str = Field(default="", max_length=300, exclude=True)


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

    async def stream_messages(self, config: ProviderConnection, model: str,
                              messages: list[dict[str, str]], max_tokens: int) -> AsyncIterator[ProviderStreamChunk]:
        """读取两家厂商的SSE，要求结束原因、严格用量及DONE齐全，不重试或拼接其他模型"""
        try:
            validate_provider_url(config.provider, config.base_url)
        except ValueError:
            raise AppError(503, "model_endpoint_invalid", "厂商地址不符合官方端点限制，请更新配置") from None
        body = dict(model=model, messages=messages, max_tokens=max_tokens, stream=True,
                    stream_options={"include_usage": True})
        if config.provider == "qwen":
            body["enable_thinking"] = False
        else:
            body["thinking"] = {"type": "disabled"}
        deadline = time.monotonic() + config.timeout_seconds
        response = None
        try:
            async with asyncio.timeout(config.timeout_seconds):
                request = self.client.build_request(
                    "POST", config.base_url + "/chat/completions", json=body,
                    headers={"Authorization": "Bearer " + config.api_key.get_secret_value(),
                             "Accept": "text/event-stream"},
                    timeout=httpx.Timeout(config.timeout_seconds, connect=5),
                )
                response = await self.client.send(request, stream=True, follow_redirects=False)
            if response.status_code in {401, 403}:
                raise AppError(502, "model_auth_failed", "厂商鉴权失败，请核对凭据及模型权限")
            if response.status_code == 429:
                raise AppError(429, "model_rate_limited", "厂商请求受限，请核对用量后再决定是否重试")
            if 500 <= response.status_code <= 599:
                raise AppError(502, "model_server_error", "厂商服务暂时不可用，请核对用量")
            if response.status_code != 200:
                raise AppError(502, "model_rejected", "厂商未成功处理请求，请核对模型权限、余额及参数")
            if response.headers.get("content-type", "").split(";")[0].strip().lower() != "text/event-stream":
                raise AppError(502, "invalid_model_stream", "厂商未返回SSE，已保留预占等待核对")
            lines = response.aiter_lines().__aiter__()
            data = []
            size = 0
            finished = False
            usage_seen = False
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError
                async with asyncio.timeout(remaining):
                    line = await anext(lines, None)
                if line is None:
                    raise AppError(502, "model_stream_incomplete", "模型流中断，已保留预占等待核对")
                if line.startswith(":"):
                    continue
                if line.startswith("data:"):
                    value = line[5:].lstrip(" ")
                    size += len(value)
                    if size > 65536:
                        raise AppError(502, "invalid_model_stream", "模型流事件过大，已保留预占等待核对")
                    data.append(value)
                if line or not data:
                    continue
                payload = "\n".join(data)
                data, size = [], 0
                if payload == "[DONE]":
                    if not finished or not usage_seen:
                        raise AppError(502, "model_stream_incomplete", "模型流缺少结束状态或用量，已保留预占等待核对")
                    return
                try:
                    raw = json.loads(payload)
                    chunk = ProviderStreamChunk.model_validate(raw)
                except (ValueError, ValidationError):
                    raise AppError(502, "invalid_model_stream", "模型流格式异常，已保留预占等待核对") from None
                if usage_seen:
                    raise AppError(502, "invalid_model_stream", "最终用量后仍有数据，已保留预占等待核对")
                if chunk.choices:
                    choice = chunk.choices[0]
                    delta = raw["choices"][0]["delta"]
                    if finished or delta.get("tool_calls") or delta.get("function_call") or delta.get("reasoning_content"):
                        raise AppError(502, "invalid_model_stream", "模型流超出纯文本范围，已保留预占等待核对")
                    finished = choice.finish_reason is not None
                if chunk.usage is not None:
                    if not finished:
                        raise AppError(502, "invalid_model_usage", "结束前收到用量，已保留预占等待核对")
                    usage_seen = True
                chunk.provider_request_id = response.headers.get("x-request-id", "")[:300]
                yield chunk
        except AppError as error:
            error.provider_request_id = response.headers.get("x-request-id", "")[:300] if response is not None else ""
            raise
        except (httpx.RequestError, TimeoutError) as cause:
            if response is None and isinstance(cause, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)):
                error = AppError(502, "model_not_dispatched", "未能建立厂商连接，本次未发送模型请求")
            elif isinstance(cause, (httpx.TimeoutException, TimeoutError)):
                error = AppError(504, "model_timeout", "模型流超时，可能已产生费用，请先核对用量")
            else:
                error = AppError(502, "model_unavailable", "模型流连接失败，可能已产生费用，请先核对用量")
            error.provider_request_id = response.headers.get("x-request-id", "")[:300] if response is not None else ""
            raise error from None
        finally:
            if response is not None:
                with anyio.CancelScope(shield=True):
                    await response.aclose()
