"""流式厂商适配与网关结算隔离回归，不连接真实厂商或数据库"""

import asyncio
import json
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from pydantic import SecretStr

from blm_ai_platform.platform_gateway import invocation
from blm_ai_platform.platform_gateway.invocation_schemas import CompletionInput
from blm_ai_platform.platform_gateway.model_client import ModelClient, ProviderConnection, ProviderStreamChunk
from blm_ai_platform.shared.errors import AppError


def event(content=None, finish=None, usage=None):
    result = dict(choices=[] if content is None and finish is None else
                  [dict(index=0, delta=dict(content=content or ""), finish_reason=finish)])
    if usage is not None:
        result["usage"] = usage
    return result


USAGE = dict(prompt_tokens=10, completion_tokens=2, total_tokens=12)


class ProviderStreamTests(IsolatedAsyncioTestCase):
    async def collect(self, payloads, *, provider="deepseek", status=200, content_type="text/event-stream", error=None):
        self.calls = []

        def handle(request):
            self.calls.append(request)
            if error:
                raise error
            text = "".join("data: " + (value if isinstance(value, str) else json.dumps(value)) + "\n\n" for value in payloads)
            return httpx.Response(status, headers={"content-type": content_type, "x-request-id": "vendor-text-42"}, text=text)

        config = ProviderConnection(provider=provider, provider_id=1, version=0, timeout_seconds=3,
            base_url="https://api.deepseek.com" if provider == "deepseek" else "https://dashscope.aliyuncs.com/compatible-mode/v1",
            api_key=SecretStr("synthetic-key"))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            return [chunk async for chunk in ModelClient(client).stream_messages(config, "fixture", [dict(role="user", content="你好")], 16)]

    async def test_both_providers_accept_separate_final_usage_and_send_no_retry(self):
        for provider in ("deepseek", "qwen"):
            with self.subTest(provider=provider):
                chunks = await self.collect([event("回答"), event(finish="stop"), event(usage=USAGE), "[DONE]"], provider=provider)
                self.assertEqual(chunks[0].choices[0].delta.content, "回答")
                self.assertEqual(chunks[-1].usage.total_tokens, 12)
                self.assertEqual(len(self.calls), 1)
                body = json.loads(self.calls[0].content)
                self.assertEqual(body["stream_options"], {"include_usage": True})
                self.assertTrue(body["stream"])

    async def test_usage_can_share_finish_chunk(self):
        chunks = await self.collect([event("回答", "stop", USAGE), "[DONE]"])
        self.assertEqual(chunks[0].usage.total_tokens, 12)
        self.assertEqual(chunks[0].provider_request_id, "vendor-text-42")
        self.assertNotIn("provider_request_id", chunks[0].model_dump())

    async def test_missing_done_finish_or_usage_is_incomplete(self):
        for payloads in ([event("partial")], [event("partial"), "[DONE]"],
                         [event("answer", "stop"), "[DONE]"], [event("answer", "stop", USAGE)]):
            with self.subTest(payloads=payloads), self.assertRaises(AppError) as caught:
                await self.collect(payloads)
            self.assertEqual(caught.exception.code, "model_stream_incomplete")
            self.assertEqual(len(self.calls), 1)

    async def test_malformed_or_oversized_event_is_rejected(self):
        for payload in ("invalid-json", "x" * 65537, dict(choices=[dict(index=0, delta=dict(content=2))])):
            with self.subTest(payload_type=type(payload).__name__), self.assertRaises(AppError) as caught:
                await self.collect([payload])
            self.assertEqual(caught.exception.code, "invalid_model_stream")

    async def test_tools_and_reasoning_are_rejected(self):
        for field in ("tool_calls", "function_call", "reasoning_content"):
            payload = dict(choices=[dict(index=0, delta={field: [{"name": "fixture"}]})])
            with self.subTest(field=field), self.assertRaises(AppError) as caught:
                await self.collect([payload])
            self.assertEqual(caught.exception.code, "invalid_model_stream")

    async def test_data_after_final_usage_is_rejected(self):
        with self.assertRaises(AppError) as caught:
            await self.collect([event("answer", "stop", USAGE), event("extra"), "[DONE]"])
        self.assertEqual(caught.exception.code, "invalid_model_stream")

    async def test_usage_before_finish_or_noninteger_tokens_are_rejected(self):
        for payload, code in ((event(usage=USAGE), "invalid_model_usage"),
                (event("answer", "stop", {**USAGE, "prompt_tokens": 10.5}), "invalid_model_stream")):
            with self.subTest(code=code), self.assertRaises(AppError) as caught:
                await self.collect([payload])
            self.assertEqual(caught.exception.code, code)

    async def test_http_failures_and_non_sse_do_not_retry(self):
        for status, media, code in ((401, "text/event-stream", "model_auth_failed"),
                (429, "text/event-stream", "model_rate_limited"), (500, "text/event-stream", "model_server_error"),
                (200, "application/json", "invalid_model_stream")):
            with self.subTest(status=status, media=media), self.assertRaises(AppError) as caught:
                await self.collect([], status=status, content_type=media)
            self.assertEqual(caught.exception.code, code)
            self.assertEqual(len(self.calls), 1)
            self.assertEqual(caught.exception.provider_request_id, "vendor-text-42")

    async def test_connection_failure_is_distinct_from_uncertain_timeout(self):
        for error, code in ((httpx.ConnectError("fixture"), "model_not_dispatched"),
                            (httpx.ReadTimeout("fixture"), "model_timeout")):
            with self.subTest(code=code), self.assertRaises(AppError) as caught:
                await self.collect([], error=error)
            self.assertEqual(caught.exception.code, code)


class GatewayStreamTests(IsolatedAsyncioTestCase):
    def response(self, *, failure=None, include_usage=True):
        async def chunks(*args):
            yield ProviderStreamChunk.model_validate(event("answer", "stop", USAGE))
            if failure:
                raise failure

        self.db = MagicMock()
        self.db.__aenter__ = AsyncMock(return_value=self.db)
        self.db.__aexit__ = AsyncMock(return_value=False)
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
            storage=SimpleNamespace(session_factory=MagicMock(return_value=self.db)),
            model_client=SimpleNamespace(stream_messages=chunks))))
        body = CompletionInput(model="fixture", messages=[dict(role="user", content="question")], max_tokens=16,
                               stream=True, stream_options=dict(include_usage=include_usage))
        return invocation.CompletionStreamResponse(request, SimpleNamespace(id="201"), body, 1, None,
                                                  dict(model_code="fixture"), {})

    async def test_done_is_emitted_only_after_successful_settlement(self):
        response = self.response()
        with patch.object(invocation, "settle_model_usage", new=AsyncMock()) as settle:
            iterator = response.body_iterator
            self.assertIn("answer", await anext(iterator))
            settle.assert_not_awaited()
            self.assertIn('"total_tokens": 12', await anext(iterator))
            settle.assert_awaited_once()
            self.assertEqual(await anext(iterator), "data: [DONE]\n\n")
            await iterator.aclose()
        self.assertTrue(response.finalized)

    async def test_settlement_failure_sends_error_without_done(self):
        response = self.response()
        with patch.object(invocation, "settle_model_usage", new=AsyncMock(side_effect=AppError(409, "reservation_inconsistent", "fixture"))), \
                patch.object(invocation, "record_invocation_failure", new=AsyncMock()) as failure:
            output = "".join([item async for item in response.body_iterator])
        self.assertIn("reservation_inconsistent", output)
        self.assertNotIn("[DONE]", output)
        failure.assert_awaited_once()

    async def test_incomplete_stream_does_not_settle(self):
        response = self.response(failure=AppError(502, "model_stream_incomplete", "fixture"))
        with patch.object(invocation, "settle_model_usage", new=AsyncMock()) as settle, \
                patch.object(invocation, "record_invocation_failure", new=AsyncMock()) as failure:
            output = "".join([item async for item in response.body_iterator])
        settle.assert_not_awaited()
        failure.assert_awaited_once()
        self.assertNotIn("[DONE]", output)

    async def test_usage_is_omitted_when_client_does_not_request_it(self):
        response = self.response(include_usage=False)
        with patch.object(invocation, "settle_model_usage", new=AsyncMock()) as settle:
            output = "".join([item async for item in response.body_iterator])
        settle.assert_awaited_once()
        self.assertNotIn('"usage"', output)
        self.assertIn("[DONE]", output)

    async def test_client_disconnect_closes_upstream_and_records_pending_failure_once(self):
        response = self.response()
        sent = asyncio.Event()
        closed = []

        async def chunks(*args):
            try:
                yield ProviderStreamChunk.model_validate(event("partial"))
                await asyncio.Event().wait()
            finally:
                closed.append(True)

        response.request.app.state.model_client.stream_messages = chunks

        async def receive():
            await sent.wait()
            return dict(type="http.disconnect")

        async def send(message):
            if message["type"] == "http.response.body":
                sent.set()

        with patch.object(invocation, "settle_model_usage", new=AsyncMock()) as settle, \
                patch.object(invocation, "record_invocation_failure", new=AsyncMock()) as failure:
            await asyncio.wait_for(response({}, receive, send), timeout=2)
        settle.assert_not_awaited()
        failure.assert_awaited_once()
        self.assertEqual(failure.call_args.args[4].code, "invocation_interrupted")
        self.assertEqual(closed, [True])
