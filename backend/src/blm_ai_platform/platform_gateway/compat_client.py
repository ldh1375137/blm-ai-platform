"""原生Responses及Chat Completions传输，不翻译工具协议，不在传输层重试"""

import asyncio
import json
import time

import anyio
import httpx

from blm_ai_platform.platform_gateway.model_client import validate_provider_url
from blm_ai_platform.platform_gateway.schemas import TokenUsage
from blm_ai_platform.shared.errors import AppError


def response_usage(value, responses):
    usage = value.get("usage")
    if not isinstance(usage, dict):
        return None
    try:
        return TokenUsage.model_validate(dict(
            prompt_tokens=usage.get("input_tokens" if responses else "prompt_tokens"),
            completion_tokens=usage.get("output_tokens" if responses else "completion_tokens"),
            total_tokens=usage.get("total_tokens"),
        ))
    except ValueError:
        raise AppError(502, "invalid_model_usage", "厂商用量格式异常，保留预占等待核对") from None


def validate_output(value, responses):
    if not isinstance(value, dict) or value.get("error"):
        error = AppError(502, "model_generation_failed", "厂商未完成生成，保留预占等待核对")
        error.usage = response_usage(value, responses) if isinstance(value, dict) else None
        raise error
    if responses:
        if value.get("status") not in {"completed", "incomplete"} or not isinstance(value.get("output"), list):
            raise AppError(502, "invalid_model_response", "厂商响应缺少终态或输出")
        for item in value["output"]:
            if not isinstance(item, dict) or not isinstance(item.get("type"), str) or item.get("type") not in {
                "message", "reasoning", "function_call", "custom_tool_call"
            }:
                raise AppError(502, "unsupported_model_output", "厂商返回未批准的工具或输出类型")
            if item["type"] == "custom_tool_call" and item.get("name") != "apply_patch":
                raise AppError(502, "unsupported_model_output", "厂商返回未批准的自定义工具")
    else:
        choices = value.get("choices")
        if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict) or \
            not isinstance(choices[0].get("finish_reason"), str) or choices[0].get("finish_reason") not in {
            "stop", "length", "tool_calls", "content_filter"
        }:
            raise AppError(502, "invalid_model_response", "厂商响应缺少有效结束原因")
        message = choices[0].get("message", {})
        if not isinstance(message, dict) or message.get("reasoning_content"):
            raise AppError(502, "unsupported_model_output", "厂商返回未批准的消息或思考内容")
        if not message.get("content") and not message.get("tool_calls") and choices[0]["finish_reason"] != "content_filter":
            raise AppError(502, "empty_model_response", "厂商未返回文本或工具调用")


async def native_events(client, config, payload, *, responses):
    """保留协议事件顺序，SSE缺少终态、用量或DONE时失败；关闭连接并转换受控错误"""
    if responses and config.provider != "deepseek":
        raise AppError(422, "responses_provider_unsupported", "当前仅DeepSeek部署支持原生Responses")
    try:
        validate_provider_url(config.provider, config.base_url)
    except ValueError:
        raise AppError(503, "model_endpoint_invalid", "厂商地址不符合官方端点限制") from None
    response = None
    request_id = ""
    deadline = time.monotonic() + config.timeout_seconds
    streaming = payload["stream"]
    try:
        async with asyncio.timeout(config.timeout_seconds):
            request = client.build_request("POST", config.base_url + ("/responses" if responses else "/chat/completions"),
                json=payload, headers={"Authorization": "Bearer " + config.api_key.get_secret_value(),
                    "Accept": "text/event-stream" if streaming else "application/json"},
                timeout=httpx.Timeout(config.timeout_seconds, connect=5))
            response = await client.send(request, stream=True, follow_redirects=False)
        request_id = response.headers.get("x-request-id", "")[:300]
        if response.status_code in {401, 403}:
            raise AppError(502, "model_auth_failed", "厂商鉴权或模型权限失败，请管理员核对部署")
        if response.status_code == 429:
            raise AppError(429, "model_rate_limited", "厂商请求受限")
        if 500 <= response.status_code <= 599:
            raise AppError(502, "model_server_error", "厂商服务暂时不可用")
        if response.status_code != 200:
            raise AppError(502, "model_rejected", "厂商拒绝请求，请核对模型、上下文及参数")
        if not streaming:
            content = bytearray()
            async with asyncio.timeout(max(0, deadline - time.monotonic())):
                async for part in response.aiter_bytes():
                    content.extend(part)
                    if len(content) > 4194304:
                        raise AppError(502, "invalid_model_response", "厂商响应超过大小限制")
            try:
                value = json.loads(content)
            except ValueError:
                raise AppError(502, "invalid_model_response", "厂商响应不是有效JSON") from None
            validate_output(value, responses)
            yield value, request_id
            return
        if response.headers.get("content-type", "").split(";")[0].strip().lower() != "text/event-stream":
            raise AppError(502, "invalid_model_stream", "厂商未返回SSE")
        lines = response.aiter_lines().__aiter__()
        data, event_name, size = [], "", 0
        sequence, terminal, usage_seen, output_seen = -1, False, False, False
        while True:
            async with asyncio.timeout(max(0, deadline - time.monotonic())):
                line = await anext(lines, None)
            if line is None:
                raise AppError(502, "model_stream_incomplete", "厂商流缺少完整终态或用量，保留预占等待核对")
            if line.startswith(":"):
                continue
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                part = line[5:].lstrip(" ")
                size += len(part.encode())
                if size > 4194304:
                    raise AppError(502, "invalid_model_stream", "厂商流事件超过大小限制")
                data.append(part)
            if line or not data:
                continue
            raw, name = "\n".join(data), event_name
            data, event_name, size = [], "", 0
            if raw == "[DONE]":
                if responses or not terminal or not usage_seen:
                    raise AppError(502, "model_stream_incomplete", "厂商流缺少结束原因或用量")
                return
            try:
                value = json.loads(raw)
            except ValueError:
                raise AppError(502, "invalid_model_stream", "厂商流事件不是有效JSON") from None
            if not isinstance(value, dict) or value.get("error"):
                raise AppError(502, "model_generation_failed", "厂商生成失败，保留预占等待核对")
            if responses:
                kind = value.get("type", "")
                number = value.get("sequence_number")
                if not isinstance(kind, str) or not kind.startswith("response.") or (name and name != kind) or \
                    type(number) is not int or number <= sequence:
                    raise AppError(502, "invalid_model_stream", "Responses事件类型或序号异常")
                if sequence == -1 and kind != "response.created":
                    raise AppError(502, "invalid_model_stream", "Responses缺少created事件")
                sequence = number
                if kind == "response.failed":
                    error = AppError(502, "model_generation_failed", "厂商生成失败，保留预占等待核对")
                    error.usage = response_usage(value.get("response") or {}, True)
                    raise error
                item = value.get("item")
                if isinstance(item, dict) and (not isinstance(item.get("type"), str) or item.get("type") not in {
                    "message", "reasoning", "function_call", "custom_tool_call"
                } or (item.get("type") == "custom_tool_call" and item.get("name") != "apply_patch")):
                    raise AppError(502, "unsupported_model_output", "厂商返回未批准的工具类型")
                terminal = kind in {"response.completed", "response.incomplete"}
                if terminal:
                    validate_output(value.get("response"), True)
                    if response_usage(value["response"], True) is None:
                        raise AppError(502, "invalid_model_usage", "Responses终态缺少用量")
                yield value, request_id
                if terminal:
                    return
            else:
                choices = value.get("choices")
                if not isinstance(choices, list) or len(choices) > 1 or usage_seen:
                    raise AppError(502, "invalid_model_stream", "厂商流选择项或用量顺序异常")
                if choices:
                    if terminal or not isinstance(choices[0], dict) or type(choices[0].get("index")) is not int or \
                        choices[0]["index"] != 0 or not isinstance(choices[0].get("delta"), dict):
                        raise AppError(502, "invalid_model_stream", "厂商流增量顺序异常")
                    delta = choices[0]["delta"]
                    if delta.get("reasoning_content") or delta.get("function_call"):
                        raise AppError(502, "unsupported_model_output", "厂商流超出文本及function工具范围")
                    output_seen = output_seen or bool(delta.get("content") or delta.get("tool_calls"))
                    finish = choices[0].get("finish_reason")
                    if finish is not None:
                        if not isinstance(finish, str) or finish not in {"stop", "length", "tool_calls", "content_filter"}:
                            raise AppError(502, "invalid_model_stream", "厂商流结束原因异常")
                        if not output_seen and finish != "content_filter":
                            raise AppError(502, "empty_model_response", "厂商流未返回文本或工具调用")
                        terminal = True
                if value.get("usage") is not None:
                    if not terminal:
                        raise AppError(502, "invalid_model_usage", "厂商流结束前收到最终用量")
                    response_usage(value, False)
                    usage_seen = True
                yield value, request_id
    except AppError as error:
        error.provider_request_id = request_id
        raise
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
        if response is not None:
            error = AppError(502, "model_unavailable", "厂商连接中断，可能已产生费用")
            error.provider_request_id = request_id
            raise error from None
        raise AppError(502, "model_not_dispatched", "未建立厂商连接，本次请求未发送") from None
    except (httpx.TimeoutException, TimeoutError):
        error = AppError(504, "model_timeout", "厂商响应超时，可能已产生费用")
        error.provider_request_id = request_id
        raise error from None
    except httpx.RequestError:
        error = AppError(502, "model_unavailable", "厂商连接中断，可能已产生费用")
        error.provider_request_id = request_id
        raise error from None
    finally:
        if response is not None:
            with anyio.CancelScope(shield=True):
                await response.aclose()
