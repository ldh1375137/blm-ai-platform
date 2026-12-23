"""兼容入口共用授权及账本；仅在输出前尝试一个已批准备用，每次独立预占"""

import asyncio
from contextlib import aclosing
import json
from uuid import UUID, uuid4, uuid5

import anyio
import sqlalchemy as sa

from blm_ai_platform.platform_gateway import invocation as ledger
from blm_ai_platform.platform_gateway.compat_client import native_events, response_usage
from blm_ai_platform.platform_gateway.invocation_models import usage_attempt
from blm_ai_platform.shared.errors import AppError


def request_key(request):
    value = request.headers.get("Idempotency-Key")
    if value is None:
        # 标准客户端不提供该扩展头，每个HTTP请求是新的计费调用，不能凭正文合并工具轮次
        return str(uuid4())
    try:
        return str(UUID(value))
    except ValueError:
        raise AppError(422, "invalid_idempotency_key", "Idempotency-Key必须为UUID") from None


def retryable(error):
    return isinstance(error, AppError) and error.code in {
        "model_not_dispatched", "model_rate_limited", "model_server_error", "model_timeout"
    }


def visible(value, responses):
    if responses:
        return value.get("type") not in {"response.created", "response.in_progress"}
    return any(choice.get("delta", {}).get("content") or choice.get("delta", {}).get("tool_calls") or
               choice.get("finish_reason") for choice in value.get("choices", []))


def logical_model(value, model):
    value = dict(value)
    value.pop("instructions", None)
    if "model" in value:
        value["model"] = model
    if isinstance(value.get("response"), dict):
        value["response"] = {**value["response"], "model": model}
        value["response"].pop("instructions", None)
    return value


async def save_provider_id(session, attempt_id, price, actor, provider_id):
    snapshot = {**price, "routing": {**price["routing"], "provider_request_id": provider_id}}
    await session.execute(usage_attempt.update().where(usage_attempt.c.id == attempt_id,
        usage_attempt.c.status == 1).values(price_snapshot=snapshot, **ledger.modification(actor)))
    await session.commit()


async def invoke(body, identity, session, request, response, *, responses):
    actor, key = identity
    command_key = request_key(request)
    attempt_id, config, route, price = await ledger.reserve(session, actor, key, body, command_key, request)
    root_id = attempt_id
    root_route_id = route["id"]
    response.headers.update({"Cache-Control": "no-store", "X-BLM-Attempt-ID": str(root_id),
        "X-BLM-Route-ID": str(route["id"]), "X-BLM-Idempotency-Key": command_key})
    if getattr(body, "prompt_cache_key", None) is not None:
        response.headers["X-BLM-Prompt-Cache"] = "unsupported; key-recorded-as-digest-only"
    if body.stream:
        return CompatibleStreamResponse(request, actor, key, body, attempt_id, config, route, price,
                                        command_key, responses)
    for index in range(2):
        usage = None
        provider_id = ""
        try:
            async with aclosing(native_events(request.app.state.model_client.client, config,
                body.provider_payload(route), responses=responses)) as events:
                value, provider_id = await anext(events)
                usage = response_usage(value, responses)
            with anyio.CancelScope(shield=True):
                await save_provider_id(session, attempt_id, price, actor, provider_id)
                row, cost = await ledger.settle_model_usage(session, attempt_id, actor, usage, price, body.max_tokens)
            response.headers.update({"X-BLM-Actual-Attempt-ID": str(attempt_id),
                "X-BLM-Fallback": "true" if index else "false", "X-BLM-Estimated-Cost": str(cost),
                "X-BLM-Currency": {1: "CNY", 2: "USD"}[row["currency"]]})
            return logical_model(value, body.model)
        except (Exception, asyncio.CancelledError) as error:
            if provider_id:
                error.provider_request_id = provider_id
            await ledger.record_invocation_failure(session, request, attempt_id, actor, error, price, usage,
                                                   undispatched=True)
            if index or not route.get("fallback_snapshot") or not retryable(error):
                raise
            actor = await request.app.state.internal_client.get_key_principal(int(actor.id))
            attempt_id, config, route, price = await ledger.reserve(session, actor, key, body,
                str(uuid5(UUID(command_key), "fallback:1")), request, fallback=True,
                root_attempt_id=root_id, fallback_reason=error.code, expected_route_id=root_route_id)


class CompatibleStreamResponse(ledger.CompletionStreamResponse):
    """沿用断开监听和取消屏蔽清理；Responses终态及Chat DONE均在结算提交后发送"""

    def __init__(self, request, actor, key, body, attempt_id, config, route, price, command_key, responses):
        self.key = key
        self.root_id = attempt_id
        self.root_route_id = route["id"]
        self.command_key = command_key
        self.responses = responses
        self.sequence = -1
        self.response_id = "resp-blm-" + str(attempt_id)
        self.provider_request_id = ""
        super().__init__(request, actor, body, attempt_id, config, route, price)
        self.headers["X-BLM-Route-ID"] = str(route["id"])
        self.headers["X-BLM-Idempotency-Key"] = command_key
        if getattr(body, "prompt_cache_key", None) is not None:
            self.headers["X-BLM-Prompt-Cache"] = "unsupported; key-recorded-as-digest-only"

    def encode(self, value):
        value = logical_model(value, self.input.model)
        if self.responses:
            self.sequence = value["sequence_number"]
            if isinstance(value.get("response"), dict):
                self.response_id = value["response"].get("id", self.response_id)
            return "event: " + value["type"] + "\ndata: " + json.dumps(value, ensure_ascii=False) + "\n\n"
        return "data: " + json.dumps(value, ensure_ascii=False) + "\n\n"

    async def record_failure(self, error):
        if self.provider_request_id:
            error.provider_request_id = self.provider_request_id
        await super().record_failure(error)

    async def events(self):
        self.started = True
        exposed = False
        try:
            for index in range(2):
                pending = []
                provider_id = ""
                terminal_event = None
                try:
                    async with aclosing(native_events(self.request.app.state.model_client.client, self.config,
                        self.input.provider_payload(self.route), responses=self.responses)) as events:
                        async for value, provider_id in events:
                            self.provider_request_id = provider_id
                            terminal = self.responses and value.get("type") in {"response.completed", "response.incomplete"}
                            source = value["response"] if terminal else value
                            usage = response_usage(source, self.responses)
                            if usage is not None:
                                self.usage = usage
                            if terminal:
                                terminal_event = value
                                continue
                            if not self.responses and value.get("usage") is not None:
                                value = {**value, "usage": None}
                                if not value.get("choices"):
                                    continue
                            if not exposed:
                                pending.append(value)
                                if len(pending) > 128:
                                    raise AppError(502, "invalid_model_stream", "厂商流未产生有效输出")
                                if not visible(value, self.responses):
                                    continue
                                exposed = True
                                for item in pending:
                                    yield self.encode(item)
                                pending = []
                            else:
                                yield self.encode(value)
                    with anyio.CancelScope(shield=True):
                        async with self.request.app.state.storage.session_factory() as session:
                            await save_provider_id(session, self.attempt_id, self.price, self.actor, provider_id)
                            await ledger.settle_model_usage(session, self.attempt_id, self.actor, self.usage,
                                                            self.price, self.input.max_tokens)
                        self.finalized = True
                    for item in pending:
                        yield self.encode(item)
                    if self.responses:
                        yield self.encode(terminal_event)
                    else:
                        if (self.input.stream_options or {}).get("include_usage"):
                            yield "data: " + json.dumps(dict(id="chatcmpl-blm-" + str(self.attempt_id),
                                object="chat.completion.chunk", created=self.created, model=self.input.model,
                                choices=[], usage=self.usage.model_dump())) + "\n\n"
                        yield "data: [DONE]\n\n"
                    return
                except Exception as error:
                    if provider_id:
                        error.provider_request_id = provider_id
                    await self.record_failure(error)
                    if exposed or index or not self.route.get("fallback_snapshot") or not retryable(error):
                        raise
                    self.actor = await self.request.app.state.internal_client.get_key_principal(int(self.actor.id))
                    async with self.request.app.state.storage.session_factory() as session:
                        attempt_id, config, route, price = await ledger.reserve(session, self.actor, self.key,
                            self.input, str(uuid5(UUID(self.command_key), "fallback:1")), self.request, fallback=True,
                            root_attempt_id=self.root_id, fallback_reason=error.code, expected_route_id=self.root_route_id)
                    self.attempt_id, self.config, self.route, self.price = attempt_id, config, route, price
                    self.usage, self.finalized = None, False
                    self.provider_request_id = ""
        except Exception as error:
            if not self.finalized:
                await self.record_failure(error)
            code = error.code if isinstance(error, AppError) else "invocation_interrupted"
            details = dict(code=code, message="模型调用未完成，请先核对用量记录", attempt_id=str(self.root_id))
            if self.responses:
                yield self.encode(dict(type="response.failed", sequence_number=self.sequence + 1,
                    response=dict(id=self.response_id, object="response", status="failed", model=self.input.model,
                                  output=[], error=details)))
            else:
                yield "data: " + json.dumps({"error": details}, ensure_ascii=False) + "\n\n"
