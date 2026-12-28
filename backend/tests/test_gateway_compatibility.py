"""网关兼容与可靠性隔离回归；HTTP、身份及存储均为受控替身。"""

import asyncio
import json
from contextlib import ExitStack
from decimal import Decimal
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

import httpx
from pydantic import SecretStr, ValidationError
from starlette.responses import Response

from blm_ai_platform.platform_gateway import compatibility, invocation
from blm_ai_platform.platform_gateway.access import access_database
from blm_ai_platform.platform_gateway.compat_client import native_events
from blm_ai_platform.platform_gateway.compat_schemas import CompatibleCompletionInput, ResponsesInput
from blm_ai_platform.platform_gateway.model_client import ProviderConnection
from blm_ai_platform.platform_gateway.invocation_schemas import CompletionInput
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.app_factory import create_service_app
from blm_ai_platform.shared.settings import ServiceSettings


CONFIG = ProviderConnection(provider="deepseek", provider_id=1, version=0, timeout_seconds=2,
                            base_url="https://api.deepseek.com", api_key=SecretStr("fixture-only"))
USAGE = dict(input_tokens=10, output_tokens=2, total_tokens=12)
CHAT_USAGE = dict(prompt_tokens=10, completion_tokens=2, total_tokens=12)
KEY = "ffffffff-ffff-4fff-8fff-ffffffffffff"
ROUTE = dict(id=7, version=1, model_code="deepseek-flash", provider_code="deepseek",
             system_prompt="platform instruction", fallback_snapshot={"resource_id": 2})


def result():
    return dict(id="resp-native", model="deepseek-flash", status="completed", instructions="private",
                output=[dict(type="function_call", call_id="call-1", name="lookup", arguments='{"q":1}')],
                usage=USAGE)


def response_events():
    return [dict(type="response.created", sequence_number=0, response=dict(id="resp-native")),
            dict(type="response.output_item.added", sequence_number=1,
                 item=dict(type="function_call", call_id="call-1", name="lookup", arguments="")),
            dict(type="response.completed", sequence_number=2, response=result())]


def chat_events():
    return [dict(choices=[dict(index=0, delta=dict(tool_calls=[dict(index=0, id="call-1", type="function",
                    function=dict(name="lookup", arguments='{"q":1}'))]), finish_reason=None)]),
            dict(choices=[dict(index=0, delta={}, finish_reason="tool_calls")]),
            dict(choices=[], usage=CHAT_USAGE), "[DONE]"]


def sse(values):
    return "".join("data: " + (item if isinstance(item, str) else json.dumps(item)) + "\n\n" for item in values)


class CompatibleInputTests(TestCase):
    def test_chat_count_rejects_bool_and_float_equivalents(self):
        for value in (True, 1.0):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                CompatibleCompletionInput(model="logical", messages=[dict(role="user", content="q")], n=value)

    def test_responses_tool_round_trip_and_full_reservation(self):
        body = ResponsesInput(model="logical", instructions="client instruction", prompt_cache_key="private cache",
            input=[dict(type="function_call", call_id="a", name="lookup", arguments="{}"),
                   dict(type="function_call_output", call_id="a", output="found"),
                   dict(type="custom_tool_call", call_id="b", name="apply_patch", input="patch"),
                   dict(type="custom_tool_call_output", call_id="b", output="done")],
            tools=[dict(type="function", name="lookup", parameters={}), dict(type="custom", name="apply_patch")])
        payload = body.provider_payload(ROUTE)
        self.assertEqual(payload["model"], "deepseek-flash")
        self.assertEqual(payload["instructions"], "platform instruction\n\nclient instruction")
        self.assertEqual(payload["input"], body.input)
        self.assertNotIn("prompt_cache_key", payload)
        frozen = body.reservation_messages(ROUTE)[0]["content"]
        for text in ("platform instruction", "lookup", "found", "apply_patch"):
            self.assertIn(text, frozen)
        self.assertEqual(body.model, "logical")

    def test_forbidden_features_and_malformed_inputs_fail_validation(self):
        changes = [dict(previous_response_id="r"), dict(store=True), dict(store=0),
                   dict(parallel_tool_calls=1), dict(include=["reasoning.encrypted_content"]),
                   dict(user_id="other"), dict(reasoning={"effort": []}),
                   dict(text={"format": {"type": "json_object"}}),
                   dict(input=[dict(role="user", content=[dict(type="input_image", image_url="x")])]),
                   dict(tools=[dict(type=[], name="bad")]),
                   dict(tool_choice={"type": "function", "name": []})]
        for change in changes:
            with self.subTest(change=change), self.assertRaises(ValidationError):
                ResponsesInput.model_validate({"model": "logical", "input": "question", **change})

    def test_workbuddy_function_history_and_usage_option(self):
        body = CompatibleCompletionInput(model="logical", stream=True, stream_options=dict(include_usage=False),
            messages=[dict(role="assistant", content=None, tool_calls=[dict(id="a", type="function",
                      function=dict(name="lookup", arguments="{}"))]),
                      dict(role="tool", tool_call_id="a", content="found")],
            tools=[dict(type="function", function=dict(name="lookup", parameters={}))])
        payload = body.provider_payload(ROUTE)
        self.assertEqual(payload["stream_options"], dict(include_usage=True))
        self.assertEqual(payload["messages"][0], dict(role="system", content="platform instruction"))
        self.assertEqual(payload["messages"][1:], body.messages)

    def test_request_ids_are_per_request_and_explicit_ids_are_strict(self):
        request = SimpleNamespace(headers={})
        self.assertNotEqual(compatibility.request_key(request), compatibility.request_key(request))
        request.headers["Idempotency-Key"] = KEY
        self.assertEqual(compatibility.request_key(request), KEY)
        request.headers["Idempotency-Key"] = "bad"
        with self.assertRaises(AppError):
            compatibility.request_key(request)


class NativeTransportTests(IsolatedAsyncioTestCase):
    async def collect(self, values=None, *, responses=True, status=200, streaming=True, body=None):
        self.calls, self.replies = [], []

        def handle(request):
            self.calls.append(request)
            reply = httpx.Response(status, headers={"content-type": "text/event-stream", "x-request-id": "vendor-42"},
                                   content=sse(values).encode() if streaming else json.dumps(body).encode())
            self.replies.append(reply)
            return reply

        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            return [value async for value in native_events(client, CONFIG, dict(stream=streaming), responses=responses)]

    async def test_native_responses_preserve_tools_ids_and_terminate_without_done(self):
        values = response_events()
        self.assertEqual(await self.collect(values), [(v, "vendor-42") for v in values])
        self.assertTrue(self.replies[0].is_closed)
        self.assertEqual(self.calls[0].url.path, "/responses")
        self.assertEqual(len(self.calls), 1)

    async def test_workbuddy_stream_preserves_function_deltas_and_usage(self):
        values = chat_events()
        self.assertEqual(await self.collect(values, responses=False), [(v, "vendor-42") for v in values[:-1]])
        self.assertEqual(self.calls[0].url.path, "/chat/completions")

    async def test_missing_terminal_usage_or_done_is_not_success(self):
        cases = [(True, response_events()[:-1]),
                 (True, [response_events()[0], dict(type="response.completed", sequence_number=1,
                                                  response={**result(), "usage": None})]),
                 (False, chat_events()[:-1]), (False, chat_events()[:2] + ["[DONE]"])]
        for protocol, values in cases:
            with self.subTest(protocol=protocol, values=values), self.assertRaises(AppError):
                await self.collect(values, responses=protocol)
            self.assertTrue(self.replies[-1].is_closed)

    async def test_sequence_and_unapproved_tools_are_rejected(self):
        cases = [[response_events()[1]],
                 [response_events()[0], dict(type="response.in_progress", sequence_number=0)],
                 [response_events()[0], dict(type="response.output_item.added", sequence_number=1,
                                             item=dict(type="web_search_call"))]]
        for values in cases:
            with self.subTest(values=values), self.assertRaises(AppError):
                await self.collect(values)

    async def test_http_errors_are_classified_without_retry_and_keep_vendor_id(self):
        for status, code in ((401, "model_auth_failed"), (403, "model_auth_failed"),
                             (429, "model_rate_limited"), (500, "model_server_error"), (400, "model_rejected")):
            with self.subTest(status=status), self.assertRaises(AppError) as caught:
                await self.collect([], status=status)
            self.assertEqual(caught.exception.code, code)
            self.assertEqual(caught.exception.provider_request_id, "vendor-42")
            self.assertEqual(len(self.calls), 1)
            self.assertTrue(self.replies[0].is_closed)

    async def test_nonstream_function_result_is_preserved(self):
        self.assertEqual((await self.collect(streaming=False, body=result()))[0][0], result())

    async def test_malformed_chat_choices_fail_with_controlled_error(self):
        for malformed in (None, 1, "bad", dict(index=False, delta={}), dict(index=0, delta={}, finish_reason=[])):
            with self.subTest(malformed=malformed), self.assertRaises(AppError):
                await self.collect([dict(choices=[malformed])], responses=False)

    async def test_nonstream_malformed_chat_choice_is_controlled(self):
        for malformed in (None, dict(finish_reason=[])):
            with self.subTest(malformed=malformed), self.assertRaises(AppError):
                await self.collect(responses=False, streaming=False, body=dict(choices=[malformed]))


class CompatibleRoutingTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.actor = SimpleNamespace(id="201", username="fixture")
        self.db = MagicMock()
        self.db.__aenter__ = AsyncMock(return_value=self.db)
        self.db.__aexit__ = AsyncMock(return_value=False)
        self.price = dict(routing={}, input_per_million="2", output_per_million="4")
        self.request = SimpleNamespace(headers={"Idempotency-Key": KEY}, app=SimpleNamespace(state=SimpleNamespace(
            model_client=SimpleNamespace(client=object()),
            internal_client=SimpleNamespace(get_key_principal=AsyncMock(return_value=self.actor)),
            storage=SimpleNamespace(session_factory=MagicMock(return_value=self.db)))))
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.reserve = self.stack.enter_context(patch.object(invocation, "reserve", new=AsyncMock(
            side_effect=[(1, CONFIG, ROUTE.copy(), self.price), (2, CONFIG, ROUTE.copy(), self.price)])))
        self.settle = self.stack.enter_context(patch.object(invocation, "settle_model_usage", new=AsyncMock(
            return_value=(dict(currency=1), Decimal("0.1")))))
        self.failure = self.stack.enter_context(patch.object(invocation, "record_invocation_failure", new=AsyncMock()))
        self.save = self.stack.enter_context(patch.object(compatibility, "save_provider_id", new=AsyncMock()))

    def provider(self, batches):
        async def events(*args, **kwargs):
            batch = batches.pop(0)
            for value in batch:
                if isinstance(value, Exception):
                    raise value
                yield value, "vendor-42"
        self.stack.enter_context(patch.object(compatibility, "native_events", events))

    async def invoke(self, *, stream=False, responses=True):
        body = (ResponsesInput(model="logical", input="question", max_output_tokens=16, stream=stream) if responses else
                CompatibleCompletionInput(model="logical", messages=[dict(role="user", content="question")],
                                          max_tokens=16, stream=stream, stream_options=dict(include_usage=True) if stream else None))
        self.http_response = Response()
        return await compatibility.invoke(body, (self.actor, dict(id=3)), self.db, self.request,
                                          self.http_response, responses=responses)

    async def test_nonstream_fallback_rereserves_and_refreshes_identity(self):
        self.provider([[AppError(504, "model_timeout", "fixture")], [result()]])
        value = await self.invoke()
        self.assertEqual(value["model"], "logical")
        self.assertNotIn("instructions", value)
        self.assertEqual(self.http_response.headers["X-BLM-Actual-Attempt-ID"], "2")
        self.failure.assert_awaited_once()
        self.assertEqual(self.settle.call_args.args[1], 2)
        backup = self.reserve.call_args
        self.assertTrue(backup.kwargs["fallback"])
        self.assertEqual(backup.kwargs["root_attempt_id"], 1)
        self.assertEqual(backup.kwargs["expected_route_id"], 7)
        self.assertNotEqual(backup.args[4], KEY)
        UUID(backup.args[4])
        self.request.app.state.internal_client.get_key_principal.assert_awaited_once_with(201)

    async def test_auth_rejection_does_not_fallback(self):
        self.provider([[AppError(502, "model_auth_failed", "fixture")]])
        with self.assertRaises(AppError):
            await self.invoke()
        self.assertEqual(self.reserve.await_count, 1)
        self.settle.assert_not_awaited()

    async def test_second_failure_stops_after_two_attempts(self):
        self.provider([[AppError(429, "model_rate_limited", "fixture")]] * 2)
        with self.assertRaises(AppError):
            await self.invoke()
        self.assertEqual(self.reserve.await_count, 2)
        self.assertEqual(self.failure.await_count, 2)
        self.settle.assert_not_awaited()

    async def test_backup_budget_rejection_does_not_dispatch_again(self):
        batches = [[AppError(504, "model_timeout", "fixture")], [result()]]
        self.provider(batches)
        self.reserve.side_effect = [(1, CONFIG, ROUTE.copy(), self.price), AppError(429, "monthly_budget_exceeded", "fixture")]
        with self.assertRaises(AppError) as caught:
            await self.invoke()
        self.assertEqual(caught.exception.code, "monthly_budget_exceeded")
        self.assertEqual(len(batches), 1)
        self.settle.assert_not_awaited()

    async def test_stream_terminal_is_sent_after_settlement(self):
        self.provider([response_events()])
        response = await self.invoke(stream=True)
        iterator = response.body_iterator
        self.assertIn("response.created", await anext(iterator))
        self.settle.assert_not_awaited()
        self.assertIn("function_call", await anext(iterator))
        self.assertIn("response.completed", await anext(iterator))
        self.settle.assert_awaited_once()
        await iterator.aclose()
        self.assertTrue(response.finalized)

    async def test_stream_lifecycle_can_fallback_before_visible_output(self):
        self.provider([[response_events()[0], AppError(504, "model_timeout", "fixture")], response_events()])
        response = await self.invoke(stream=True)
        text = "".join([part async for part in response.body_iterator])
        self.assertEqual(text.count("event: response.created"), 1)
        self.assertIn("event: response.completed", text)
        self.assertNotIn("[DONE]", text)
        self.assertEqual(self.reserve.await_count, 2)
        self.assertEqual(self.settle.call_args.args[1], 2)

    async def test_partial_tool_output_disables_fallback(self):
        self.provider([response_events()[:2] + [AppError(504, "model_timeout", "fixture")]])
        response = await self.invoke(stream=True)
        text = "".join([part async for part in response.body_iterator])
        self.assertIn("response.failed", text)
        self.assertNotIn("response.completed", text)
        self.assertEqual(self.reserve.await_count, 1)
        self.failure.assert_awaited_once()
        self.settle.assert_not_awaited()

    async def test_settlement_failure_suppresses_success_terminal(self):
        self.provider([response_events()])
        self.settle.side_effect = AppError(409, "reservation_inconsistent", "fixture")
        response = await self.invoke(stream=True)
        text = "".join([part async for part in response.body_iterator])
        self.assertIn("reservation_inconsistent", text)
        self.assertNotIn("response.completed", text)
        self.assertEqual(self.reserve.await_count, 1)

    async def test_chat_usage_and_done_follow_settlement(self):
        self.provider([chat_events()[:-1]])
        response = await self.invoke(stream=True, responses=False)
        text = "".join([part async for part in response.body_iterator])
        self.assertIn("lookup", text)
        self.assertEqual(text.count('"total_tokens": 12'), 1)
        self.assertTrue(text.endswith("data: [DONE]\n\n"))
        self.settle.assert_awaited_once()

    async def test_disconnect_closes_native_stream_without_settlement(self):
        closed, sent = [], asyncio.Event()

        async def events(*args, **kwargs):
            try:
                for value in response_events()[:2]:
                    yield value, "vendor-42"
                await asyncio.Event().wait()
            finally:
                closed.append(True)

        self.stack.enter_context(patch.object(compatibility, "native_events", events))
        response = await self.invoke(stream=True)

        async def receive():
            await sent.wait()
            return dict(type="http.disconnect")

        async def send(message):
            if message["type"] == "http.response.body":
                sent.set()

        await asyncio.wait_for(response({}, receive, send), 2)
        self.assertEqual(closed, [True])
        self.failure.assert_awaited_once()
        self.settle.assert_not_awaited()


class CompatibleReservationTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.actor = SimpleNamespace(id="201", username="fixture", department_id="10", admin=False)
        self.product = dict(id=5)
        backup = dict(resource_id=12, provider_id=11, provider_code="deepseek", model_code="deepseek-v4-pro",
                      base_url=CONFIG.base_url, price=dict(currency="USD", input_per_million="3",
                      output_per_million="5", max_output_tokens=16, source="approved backup"))
        self.route = {**ROUTE, "resource_id": 2, "provider_id": 1, "base_url": CONFIG.base_url,
                      "fallback_snapshot": backup}
        self.resource = dict(thinking_mode=2, context_window=32768, debug_max_tokens=16)
        self.price = dict(id=8, lock_version=3, currency=1, input_per_million="2", output_per_million="4",
                          max_output_tokens=16, source="primary")
        rows = MagicMock()
        rows.mappings.return_value.one_or_none.side_effect = [self.product, self.price, dict(ciphertext="fixture", encryption_version=1)]
        rows.mappings.return_value.one.side_effect = [self.resource, dict(lock_version=2, timeout_seconds=2)] + [
            dict(id=i, used_amount=Decimal("0.1"), reserved_amount=Decimal("0.2")) for i in range(21, 25)]
        self.db = SimpleNamespace(execute=AsyncMock(return_value=rows), rollback=AsyncMock(),
                                  scalar=AsyncMock(side_effect=[None, None, 0]), commit=AsyncMock())
        self.request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(settings=SimpleNamespace(
            model_credentials_master_key=SecretStr("fixture")))))
        self.request.app.state.internal_client = SimpleNamespace(
            get_key_principal=AsyncMock(return_value=self.actor))
        self.body = ResponsesInput(model="logical", input="question", prompt_cache_key="private cache")
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        values = dict(lock_key_account={}, lock_product=self.product,
            resolve_grant=(dict(id=6, currency=1), self.route), resource_snapshot={},
            budget_limits=[Decimal("10")] * 4,
            load_currency=dict(currency=1, usd_cny=Decimal(7), lock_version=1, source="fixture",
                               rate_date=None, fetched_at=None))
        for name, value in values.items():
            self.stack.enter_context(patch.object(invocation, name, new=AsyncMock(return_value=value)))
        self.stack.enter_context(patch.object(invocation, "route_matches", return_value=True))
        self.stack.enter_context(patch.object(invocation, "decrypt_credential", return_value=SecretStr("fixture")))
        self.stack.enter_context(patch.object(invocation, "get_request_context", return_value=SimpleNamespace(request_id="fixture")))

    async def reserve(self, **kwargs):
        return await invocation.reserve(self.db, self.actor, None, self.body, KEY, self.request, **kwargs)

    async def test_backup_price_is_independently_converted_and_frozen_in_all_four_buckets(self):
        attempt, config, route, snapshot = await self.reserve(fallback=True, root_attempt_id=100,
            fallback_reason="model_timeout", expected_route_id=7)
        self.assertEqual(config.provider_id, 11)
        self.assertEqual(route["id"], 7)
        self.assertEqual(self.body.max_tokens, 16)
        self.assertEqual(snapshot["input_per_million"], "3")
        self.assertEqual(snapshot["exchange"]["multiplier"], "7")
        self.assertEqual(snapshot["routing"]["root_attempt_id"], "100")
        self.assertEqual(snapshot["routing"]["actual_deployment"]["resource_id"], "12")
        self.assertEqual(len(snapshot["routing"]["client_cache_key_digest"]), 64)
        inserts = [call.args[0].compile().params for call in self.db.execute.call_args_list
                   if call.args[0].is_insert and call.args[0].table.name == invocation.usage_attempt.name]
        self.assertEqual(len(inserts), 1)
        saved = inserts[0]
        self.assertEqual(saved["id"], attempt)
        self.assertEqual(saved["bucket_ids"], [21, 22, 23, 24])
        self.assertEqual(saved["reserved_amount"], invocation.converted_amount(saved["source_reserved_amount"], Decimal(7)))
        updates = [call.args[0].compile().params for call in self.db.execute.call_args_list
                   if call.args[0].is_update and call.args[0].table.name == invocation.quota_bucket.name]
        self.assertEqual(len(updates), 4)
        self.assertTrue(all(value["reserved_amount_1"] == saved["reserved_amount"] for value in updates))
        self.db.commit.assert_awaited_once()

    async def test_changed_authorization_blocks_backup_before_reservation(self):
        with self.assertRaises(AppError) as caught:
            await self.reserve(fallback=True, expected_route_id=999)
        self.assertEqual(caught.exception.code, "fallback_authorization_changed")
        self.db.commit.assert_not_awaited()

    async def test_changed_backup_deployment_blocks_reservation(self):
        self.stack.enter_context(patch.object(invocation, "route_matches", return_value=False))
        with self.assertRaises(AppError) as caught:
            await self.reserve(fallback=True, expected_route_id=7)
        self.assertEqual(caught.exception.code, "fallback_deployment_changed")
        self.db.commit.assert_not_awaited()

    async def test_unknown_context_window_blocks_dispatch_and_budget_commit(self):
        self.resource["context_window"] = 0
        with self.assertRaises(AppError) as caught:
            await self.reserve()
        self.assertEqual(caught.exception.code, "model_context_too_large")
        self.db.commit.assert_not_awaited()

    async def test_old_unknown_reservation_counts_against_backup_budget(self):
        self.stack.enter_context(patch.object(invocation, "budget_limits", new=AsyncMock(return_value=[Decimal("0.3")] * 4)))
        with self.assertRaises(AppError) as caught:
            await self.reserve(fallback=True, expected_route_id=7)
        self.assertEqual(caught.exception.code, "monthly_budget_exceeded")
        self.db.commit.assert_not_awaited()

    async def test_duplicate_idempotency_key_cannot_create_another_attempt(self):
        self.db.scalar.side_effect = [123]
        with self.assertRaises(AppError) as caught:
            await self.reserve()
        self.assertEqual(caught.exception.code, "invocation_already_recorded")
        self.db.commit.assert_not_awaited()

    async def test_private_chat_backup_uses_approved_price_and_independent_budget(self):
        self.body = CompletionInput(model="logical", messages=[dict(role="user", content="question")], max_tokens=16)
        attempt, config, route, snapshot = await self.reserve(fallback=True, root_attempt_id=100,
            fallback_reason="model_timeout", expected_route_id=7)
        self.assertEqual(config.provider_id, 11)
        self.assertEqual(snapshot["input_per_million"], "3")
        self.assertEqual(snapshot["exchange"]["multiplier"], "7")
        self.assertEqual(snapshot["routing"]["root_attempt_id"], "100")
        updates = [call.args[0].compile().params for call in self.db.execute.call_args_list
                   if call.args[0].is_update and call.args[0].table.name == invocation.quota_bucket.name]
        self.assertEqual(len(updates), 4)
        self.db.commit.assert_awaited_once()

    async def test_private_chat_backup_rejects_missing_context_before_budget_commit(self):
        self.body = CompletionInput(model="logical", messages=[dict(role="user", content="question")], max_tokens=16)
        self.resource["context_window"] = 0
        with self.assertRaises(AppError) as caught:
            await self.reserve(fallback=True, expected_route_id=7)
        self.assertEqual(caught.exception.code, "model_context_too_large")
        self.db.commit.assert_not_awaited()

    async def test_private_chat_backup_cannot_shorten_approved_output_limit(self):
        self.body = CompletionInput(model="logical", messages=[dict(role="user", content="question")], max_tokens=16)
        self.route["fallback_snapshot"]["price"]["max_output_tokens"] = 8
        with self.assertRaises(AppError) as caught:
            await self.reserve(fallback=True, expected_route_id=7)
        self.assertEqual(caught.exception.code, "price_or_output_limit")
        self.db.commit.assert_not_awaited()


class CompatibleEndpointTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        app = create_service_app("platform-gateway", description="isolated compatibility fixture",
            settings=ServiceSettings(service_name="platform-gateway", environment="test", storage_required=False, log_level="ERROR"))
        app.include_router(invocation.compat_router)

        async def database():
            yield object()

        app.dependency_overrides[access_database] = database
        app.dependency_overrides[invocation.key_identity] = lambda: (SimpleNamespace(id="201"), dict(id=3))
        self.app = app
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gateway.test")
        self.addAsyncCleanup(self.http.aclose)

    async def test_actual_responses_route_accepts_tools_without_idempotency_header(self):
        with patch.object(compatibility, "invoke", new=AsyncMock(return_value=result())) as invoke:
            response = await self.http.post("/v1/responses", json=dict(model="logical", input="q",
                tools=[dict(type="function", name="lookup", parameters={})]))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(invoke.call_args.args[0], ResponsesInput)
        self.assertTrue(invoke.call_args.kwargs["responses"])

    async def test_unsupported_stateful_parameters_never_reach_dispatch(self):
        with patch.object(compatibility, "invoke", new=AsyncMock()) as invoke:
            response = await self.http.post("/v1/responses", json=dict(model="logical", input="q", previous_response_id="secret-input"))
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("secret-input", response.text)
        invoke.assert_not_awaited()

    async def test_compaction_and_stored_response_return_explicit_501(self):
        for method, path in (("POST", "/v1/responses/compact"), ("GET", "/v1/responses/resp-native")):
            with self.subTest(path=path), patch.object(invocation, "reserve", new=AsyncMock()) as reserve:
                response = await self.http.request(method, path)
            self.assertEqual(response.status_code, 501)
            reserve.assert_not_awaited()

    async def test_revoked_identity_cannot_reach_invocation(self):
        async def rejected():
            raise AppError(401, "invalid_virtual_key", "fixture")

        self.app.dependency_overrides[invocation.key_identity] = rejected
        with patch.object(compatibility, "invoke", new=AsyncMock()) as invoke:
            response = await self.http.post("/v1/responses", json=dict(model="logical", input="q"))
        self.assertEqual(response.status_code, 401)
        invoke.assert_not_awaited()
