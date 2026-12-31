"""私有Chat状态、幂等与后台执行回归；会话存储和厂商边界使用隔离替身"""

import asyncio
import hashlib
import json
from contextlib import AsyncExitStack, ExitStack
from datetime import timedelta
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4, uuid5

import httpx
from pydantic import SecretStr

from blm_ai_platform.platform_gateway import chat
from blm_ai_platform.platform_gateway.invocation_schemas import CompletionInput
from blm_ai_platform.platform_gateway.chat_tools import ChatToolChunk
from blm_ai_platform.platform_gateway.schemas import TokenUsage
from blm_ai_platform.platform_gateway.model_client import ModelClient, ProviderConnection
from blm_ai_platform.shared.browser_auth import BrowserPrincipal
from blm_ai_platform.shared.errors import AppError


class ChatTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.actor = BrowserPrincipal(id="201", username="fixture", display_name="fixture", admin=False)
        self.db = MagicMock()
        self.db.execute = AsyncMock()
        self.db.scalar = AsyncMock(return_value=0)
        self.db.commit = AsyncMock()
        self.db.rollback = AsyncMock()
        self.db.__aenter__ = AsyncMock(return_value=self.db)
        self.db.__aexit__ = AsyncMock(return_value=False)
        self.tasks = SimpleNamespace(start_soon=MagicMock())
        self.request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(chat_tasks=self.tasks,
            storage=SimpleNamespace(session_factory=MagicMock(return_value=self.db)))))
        self.request.cookies = {}
        self.request.app.state.settings = SimpleNamespace(environment="test")
        self.request.app.state.internal_client = SimpleNamespace(business_mcp=AsyncMock(return_value={"tools": []}))
        self.request.app.state.model_client = SimpleNamespace(client=None)
        self.current = dict(id=1, active_run_id=0, next_sequence=1, title="新对话")
        mock = patch.object(chat, "require_conversation", new=AsyncMock(return_value=self.current))
        self.require = mock.start()
        self.addCleanup(mock.stop)

    async def test_modes_use_authorized_choices_and_fail_closed_without_rag(self):
        options = [dict(mode="agent", name="交班复核")]
        self.assertEqual(chat.chat_modes.match("请执行交班复核", options), options[0])
        self.assertEqual(chat.chat_modes.match("退件SOP", options)["mode"], "knowledge")
        self.assertEqual(chat.chat_modes.match("翻译示例", options)["mode"], "chat")
        self.assertIsNone(chat.chat_modes.match("查询仓库库存", options))
        self.assertFalse((await chat.knowledge_bases(self.actor, self.request))["configured"])
        self.query_results(None, [])
        with self.assertRaises(chat.AppError):
            await chat.submit_run(1, self.body(request_mode="knowledge", knowledge_base_id="test"),
                                  self.actor, self.db, self.request)
        self.tasks.start_soon.assert_not_called()

    async def test_knowledge_turn_uses_evidence_and_skips_tool_discovery(self):
        self.query_results(None, [])
        with patch.object(chat.chat_modes, "retrieve", new=AsyncMock(return_value=[dict(source="SOP",text="证据")])):
            await chat.submit_run(1, self.body(request_mode="knowledge", knowledge_base_id="test"),
                                  self.actor, self.db, self.request)
        args = self.tasks.start_soon.call_args.args
        self.assertTrue(args[-1])
        self.assertIn("证据", args[-3].messages[0].content)

    async def test_rag_authorized_sources_and_empty_evidence(self):
        from blm_ai_platform.platform_gateway import chat_modes
        self.request.app.state.settings=SimpleNamespace(environment="test", rag_url="https://example.invalid",
            rag_token=SimpleNamespace(get_secret_value=lambda: "fixture"))
        with patch.object(chat_modes, "require_capability"), patch.object(chat_modes.httpx, "AsyncClient") as factory:
            client=factory.return_value.__aenter__.return_value
            def result(items):
                response=MagicMock(status_code=200)
                response.json.return_value=dict(items=items)
                return response
            bases=result([dict(id="one",name="资料")])
            client.post.side_effect=[bases,result([dict(source="来源", text="合成证据")]),bases,result([]),bases]
            items=await chat_modes.retrieve(self.request,self.actor,"one","合成问题")
            self.assertEqual(items,[dict(source="来源",text="合成证据")])
            self.assertEqual(client.post.call_args.kwargs["json"]["user_id"],"201")
            with self.assertRaises(AppError) as empty:
                await chat_modes.retrieve(self.request,self.actor,"one","无证据")
            self.assertEqual(empty.exception.code,"rag_empty")
            with self.assertRaises(AppError) as forbidden:
                await chat_modes.retrieve(self.request,self.actor,"other","问题")
            self.assertEqual(forbidden.exception.code,"rag_denied")

    def body(self, **changes):
        return chat.RunInput.model_validate(dict(request_key=str(uuid4()), model="fixture", content="question", max_tokens=16, **changes))

    def query_results(self, previous=None, messages=()):
        previous_result, messages_result = MagicMock(), MagicMock()
        previous_result.mappings.return_value.one_or_none.return_value = previous
        messages_result.mappings.return_value.all.return_value = list(messages)
        self.db.execute.side_effect = [previous_result, messages_result] + [MagicMock()] * 10

    async def test_exact_retry_returns_existing_run_without_scheduling_or_writing(self):
        body = self.body()
        digest = hashlib.sha256(json.dumps(body.model_dump(mode="json", exclude={"skill_id","request_mode","routing_attempt","parent_run_id","knowledge_base_id"}), sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        self.query_results(dict(id=2, conversation_id=1, payload_digest=digest, is_deleted=0))
        self.current["active_run_id"] = 2
        result = await chat.submit_run(1, body, self.actor, self.db, self.request)
        self.assertEqual(result, dict(id="2", replayed=True))
        self.tasks.start_soon.assert_not_called()
        self.db.commit.assert_not_awaited()
        self.assertEqual(self.db.execute.await_count, 1)

    async def test_reused_key_with_different_payload_is_rejected(self):
        self.query_results(dict(id=2, conversation_id=1, payload_digest="different", is_deleted=0))
        with self.assertRaises(AppError) as caught:
            await chat.submit_run(1, self.body(), self.actor, self.db, self.request)
        self.assertEqual(caught.exception.code, "chat_idempotency_conflict")
        self.tasks.start_soon.assert_not_called()

    async def test_active_run_rejects_new_request(self):
        self.current["active_run_id"] = 2
        self.query_results()
        with self.assertRaises(AppError) as caught:
            await chat.submit_run(1, self.body(), self.actor, self.db, self.request)
        self.assertEqual(caught.exception.code, "chat_run_active")
        self.tasks.start_soon.assert_not_called()

    async def test_submit_persists_before_scheduling_and_keeps_multiturn_context(self):
        self.query_results(messages=[dict(role=2, content="old answer"), dict(role=1, content="old question")])
        self.tasks.start_soon.side_effect = lambda *args: self.assertEqual(self.db.commit.await_count, 1)
        await chat.submit_run(1, self.body(), self.actor, self.db, self.request)
        completion = self.tasks.start_soon.call_args.args[-3]
        self.assertEqual([item.content for item in completion.messages], ["old question", "old answer", "question"])
        self.assertTrue(completion.stream)

    async def test_regeneration_reuses_last_user_message_and_excludes_old_answer(self):
        body = chat.RunInput(request_key=str(uuid4()), model="fixture", regenerate=True, max_tokens=16)
        self.query_results(messages=[dict(id=11, sequence=2, role=2, content="old answer"),
                                     dict(id=10, sequence=1, role=1, content="question")])
        await chat.submit_run(1, body, self.actor, self.db, self.request)
        completion = self.tasks.start_soon.call_args.args[-3]
        self.assertEqual([item.content for item in completion.messages], ["question"])
        updates = [call.args[0].compile().params for call in self.db.execute.call_args_list if call.args[0].is_update]
        self.assertEqual(updates[0]["in_context"], 0)

    async def test_skill_submission_persists_snapshot_and_passes_fixed_version_to_task(self):
        self.query_results()
        snapshot = dict(id="11", version_id="12", code="fixture-skill", name="查询", version=1,
            tools=[], instructions="使用本轮事实")
        with patch.object(chat, "execution_skill", new=AsyncMock(return_value=snapshot)) as resolve:
            await chat.submit_run(1, self.body(skill_id="11"), self.actor, self.db, self.request)
        resolve.assert_awaited_once_with(self.db, self.actor, 11)
        inserts = [call.args[0].compile().params for call in self.db.execute.call_args_list if call.args[0].is_insert]
        saved = next(item for item in inserts if "skill_snapshot" in item)
        self.assertEqual((saved["skill_id"], saved["skill_version_id"], saved["skill_snapshot"]), (11, 12, snapshot))
        self.assertEqual(self.tasks.start_soon.call_args.args[-2], snapshot)

    async def test_unavailable_skill_never_persists_or_schedules_a_run(self):
        self.query_results()
        with patch.object(chat, "execution_skill", new=AsyncMock(side_effect=AppError(403, "skill_unavailable", "不可用"))):
            with self.assertRaises(AppError):
                await chat.submit_run(1, self.body(skill_id="11"), self.actor, self.db, self.request)
        self.tasks.start_soon.assert_not_called()
        self.db.commit.assert_not_awaited()
        self.assertEqual(self.db.execute.await_count, 1)

    async def test_empty_message_and_context_overflow_do_not_schedule(self):
        for content, messages, code in ((" ", [], "chat_content_empty"),
                ("new", [dict(role=1, content="中" * 11000)], "chat_context_too_large")):
            with self.subTest(code=code):
                self.query_results(messages=messages)
                body = chat.RunInput(request_key=str(uuid4()), model="fixture", content=content, max_tokens=16)
                with self.assertRaises(AppError) as caught:
                    await chat.submit_run(1, body, self.actor, self.db, self.request)
                self.assertEqual(caught.exception.code, code)
        self.tasks.start_soon.assert_not_called()

    async def test_owner_filter_includes_user_even_for_administrator(self):
        for admin in (False, True):
            actor = self.actor.model_copy(update={"admin": admin})
            params = chat.owned(chat.conversation, actor).compile().params
            self.assertEqual(params["owner_user_id_1"], 201)

    async def test_stop_sets_flag_only_for_running_states(self):
        for state, expected in (("running", True), ("succeeded", False)):
            with patch.object(chat, "run_snapshot", new=AsyncMock(return_value=dict(status=state))):
                result = await chat.stop_run(2, self.actor, self.db)
            self.assertEqual(result["stop_requested"], expected)
        self.tasks.start_soon.assert_not_called()

    async def test_stale_run_becomes_interrupted_without_releasing_budget(self):
        self.current["active_run_id"] = 2
        result = MagicMock()
        result.mappings.return_value.one.return_value = dict(id=2, status=2, attempt_id=3,
            modify_date=chat.now_utc() - timedelta(seconds=181))
        self.db.execute.return_value = result
        await chat.recover_stale(self.db, self.actor, 1)
        updates = [call.args[0] for call in self.db.execute.call_args_list if call.args[0].is_update]
        self.assertEqual([statement.table.name for statement in updates],
                         [chat.run.name, chat.usage_attempt.name, chat.conversation.name])
        self.assertEqual(updates[0].compile().params["status"], 6)
        self.assertNotIn("reserved_amount", updates[1].compile().params)

    async def test_worker_success_failure_and_pre_dispatch_stop(self):
        for mode, expected in (("success", 3), ("knowledge", 3), ("incomplete", 4), ("stop", 5), ("stop_during_stream", 5), ("settlement_failure", 4)):
            with self.subTest(mode=mode), ExitStack() as stack:
                self.db.execute.reset_mock()
                self.db.scalar.side_effect = [0, 0, 1] if mode == "stop_during_stream" else None
                self.db.scalar.return_value = 1 if mode == "stop" else 0

                async def chunks(*args):
                    if mode == "stop_during_stream":
                        await asyncio.sleep(2)
                    yield ChatToolChunk(content="answer", output_started=True,
                        usage=TokenUsage(prompt_tokens=10, completion_tokens=2, total_tokens=12))
                    yield ChatToolChunk(calls=[])
                    if mode == "incomplete":
                        raise AppError(502, "model_stream_incomplete", "fixture")

                self.request.app.state.model_client = SimpleNamespace(client=None)
                stack.enter_context(patch.object(chat, "stream_round", new=chunks))
                reserve = stack.enter_context(patch.object(chat, "reserve", new=AsyncMock(return_value=(3, None, dict(id=7, model_code="fixture", provider_code="deepseek"), {}))))
                settle = stack.enter_context(patch.object(chat, "settle_model_usage", new=AsyncMock(
                    side_effect=AppError(409, "reservation_inconsistent", "fixture") if mode == "settlement_failure" else None)))
                failure = stack.enter_context(patch.object(chat, "record_invocation_failure", new=AsyncMock()))
                body = CompletionInput(model="fixture", messages=[dict(role="user", content="question")], max_tokens=16, stream=True)
                self.request.app.state.internal_client.business_mcp.reset_mock()
                await chat.execute_run(self.request, self.actor, 2, 1, 4, body, knowledge=mode=="knowledge")
                if mode=="knowledge":
                    self.request.app.state.internal_client.business_mcp.assert_not_awaited()
                updates = [call.args[0].compile().params for call in self.db.execute.call_args_list if call.args[0].is_update]
                self.assertEqual(updates[-2]["status"], expected)
                self.assertEqual(updates[-3]["in_context"], 1 if mode == "success" else 0)
                self.assertEqual(updates[-1]["active_run_id"], 0)
                self.assertEqual(reserve.await_count, 0 if mode == "stop" else 1)
                self.assertEqual(settle.await_count, 1 if mode in {"success", "knowledge", "settlement_failure"} else 0)
                self.assertEqual(failure.await_count, 1 if mode in {"incomplete", "settlement_failure", "stop_during_stream"} else 0)

    async def fallback_run(self, *, code="model_server_error", partial=False, backup_error=False,
                           approved=True, auth_error=None, reserve_error=None, stop="", cancel=False, changed_identity=False):
        self.db.execute.reset_mock()
        self.db.scalar.return_value = 0
        calls, closed, order = [], [], []
        route = dict(id=7, model_code="primary", provider_code="deepseek", system_prompt="approved instruction",
                     fallback_snapshot={"resource_id": 12} if approved else None)
        price = dict(routing=dict(provider_request_id=""))

        async def reserve(*args, **kwargs):
            order.append("backup_reserve" if kwargs else "primary_reserve")
            if kwargs and reserve_error:
                raise AppError(403, reserve_error, "fixture")
            if kwargs and stop == "after_reserve":
                self.db.scalar.return_value = 1
            return (5, None, {**route, "model_code": "backup"}, price) if kwargs else (3, None, route, price)

        async def principal(*args):
            order.append("reauth")
            if auth_error:
                raise AppError(401, auth_error, "fixture")
            if stop == "before_reserve":
                self.db.scalar.return_value = 1
            return self.actor.model_copy(update={"id": "202"}) if changed_identity else self.actor

        async def chunks(client, config, body, route):
            model = route["model_code"]
            messages = body.provider_payload(route)["messages"]
            calls.append(model)
            try:
                if model == "primary":
                    if partial:
                        yield ChatToolChunk(content="partial", output_started=True)
                    error = AppError(502, code, "fixture")
                    error.provider_request_id = "primary-vendor"
                    raise error
                if cancel:
                    raise asyncio.CancelledError()
                if backup_error:
                    raise AppError(504, "model_timeout", "fixture")
                self.assertEqual(messages[0], dict(role="system", content="approved instruction"))
                yield ChatToolChunk(content="backup answer", output_started=True,
                    usage=TokenUsage(prompt_tokens=10, completion_tokens=2, total_tokens=12), provider_request_id="backup-vendor")
                yield ChatToolChunk(provider_request_id="backup-vendor", calls=[])
            finally:
                closed.append(model)

        self.request.cookies = {"blm_session": "synthetic-cookie"}
        self.request.app.state.settings = SimpleNamespace(environment="test")
        auth = AsyncMock(side_effect=principal)
        self.request.app.state.internal_client = SimpleNamespace(get_browser_principal=auth, business_mcp=AsyncMock(return_value={"tools": []}))
        self.request.app.state.model_client = SimpleNamespace(client=None)
        body = CompletionInput(model="logical", messages=[dict(role="user", content="question")], max_tokens=16, stream=True)
        with ExitStack() as stack:
            stack.enter_context(patch.object(chat, "stream_round", new=chunks))
            reservation = stack.enter_context(patch.object(chat, "reserve", new=AsyncMock(side_effect=reserve)))
            failure = stack.enter_context(patch.object(chat, "record_invocation_failure", new=AsyncMock(
                side_effect=lambda *args, **kwargs: order.append("failure"))))
            settle = stack.enter_context(patch.object(chat, "settle_model_usage", new=AsyncMock()))
            provider = stack.enter_context(patch.object(chat, "save_provider_id", new=AsyncMock()))
            await chat.execute_run(self.request, self.actor, 2, 1, 4, body)
        updates = [call.args[0].compile().params for call in self.db.execute.call_args_list if call.args[0].is_update]
        self.assertEqual(closed, calls)
        return SimpleNamespace(calls=calls, order=order, reserve=reservation, failure=failure, settle=settle,
                               auth=auth, provider=provider, final=updates[-2], message=updates[-3])

    async def test_approved_fallback_succeeds_once_and_links_independent_attempts(self):
        for code in ("model_not_dispatched", "model_rate_limited", "model_server_error", "model_timeout"):
            with self.subTest(code=code):
                result = await self.fallback_run(code=code)
                self.assertEqual(result.calls, ["primary", "backup"])
                self.assertEqual(result.order, ["primary_reserve", "failure", "reauth", "backup_reserve"])
                self.assertEqual(result.reserve.call_args.kwargs, dict(fallback=True, root_attempt_id=3,
                    fallback_reason=code, expected_route_id=7))
                self.assertEqual(result.reserve.call_args.args[4], str(uuid5(UUID(int=2), "fallback:1")))
                self.assertEqual(result.failure.call_args.args[2], 3)
                self.assertEqual(result.failure.call_args.args[4].provider_request_id, "primary-vendor")
                self.assertEqual(result.settle.call_args.args[1], 5)
                self.assertEqual(result.provider.call_args.args[-1], "backup-vendor")
                self.assertEqual(result.final["status"], 3)
                self.assertEqual(result.final["attempt_id"], 5)
                self.assertEqual(result.message["content"], "backup answer")

    async def test_backup_failure_is_recorded_separately_without_third_call(self):
        result = await self.fallback_run(backup_error=True)
        self.assertEqual(result.calls, ["primary", "backup"])
        self.assertEqual([call.args[2] for call in result.failure.call_args_list], [3, 5])
        self.assertEqual(result.final["status"], 4)
        result.settle.assert_not_awaited()

    async def test_partial_output_forbids_fallback_and_remains_out_of_context(self):
        result = await self.fallback_run(partial=True, code="model_timeout")
        self.assertEqual(result.calls, ["primary"])
        result.auth.assert_not_awaited()
        self.assertEqual(result.reserve.await_count, 1)
        self.assertEqual(result.message["content"], "partial")
        self.assertEqual(result.message["in_context"], 0)

    async def test_unapproved_backup_and_nonretryable_errors_never_switch(self):
        for code in ("model_auth_failed", "model_rejected", "invalid_model_stream", "model_stream_incomplete"):
            with self.subTest(code=code):
                result = await self.fallback_run(code=code)
                self.assertEqual(result.calls, ["primary"])
                result.auth.assert_not_awaited()
        result = await self.fallback_run(approved=False)
        self.assertEqual(result.reserve.await_count, 1)

    async def test_expired_browser_session_preserves_primary_failure_without_backup_reserve(self):
        result = await self.fallback_run(auth_error="login_required")
        self.assertEqual(result.reserve.await_count, 1)
        self.assertEqual(result.failure.await_count, 1)
        self.assertEqual(result.final["error_code"], "login_required")

    async def test_changed_browser_identity_forbids_backup(self):
        result = await self.fallback_run(changed_identity=True)
        self.assertEqual(result.reserve.await_count, 1)
        self.assertEqual(result.final["error_code"], "login_required")
        self.assertEqual(result.failure.await_count, 1)

    async def test_backup_permission_or_budget_rejection_does_not_overwrite_primary_ledger(self):
        for code in ("fallback_authorization_changed", "fallback_deployment_changed", "monthly_budget_exceeded"):
            with self.subTest(code=code):
                result = await self.fallback_run(reserve_error=code)
                self.assertEqual(result.calls, ["primary"])
                self.assertEqual(result.reserve.await_count, 2)
                self.assertEqual(result.failure.await_count, 1)
                self.assertEqual(result.final["error_code"], code)

    async def test_stop_before_or_after_backup_reserve_prevents_backup_dispatch(self):
        for phase in ("before_reserve", "after_reserve"):
            with self.subTest(phase=phase):
                result = await self.fallback_run(stop=phase)
                self.assertEqual(result.calls, ["primary"])
                self.assertEqual(result.final["status"], 5)
                self.assertEqual(result.reserve.await_count, 1 if phase == "before_reserve" else 2)

    async def test_service_cancellation_closes_backup_and_retains_both_attempts(self):
        result = await self.fallback_run(cancel=True)
        self.assertEqual(result.calls, ["primary", "backup"])
        self.assertEqual(result.final["status"], 6)
        self.assertEqual([call.args[2] for call in result.failure.call_args_list], [3, 5])
        result.settle.assert_not_awaited()

    async def test_text_http_500_switches_to_backup_and_preserves_vendor_ids(self):
        calls, replies = [], []

        def handle(request):
            calls.append(json.loads(request.content))
            text = 'data: ' + json.dumps(dict(choices=[dict(index=0, delta=dict(content="answer"), finish_reason="stop")],
                usage=dict(prompt_tokens=10, completion_tokens=2, total_tokens=12))) + '\n\ndata: [DONE]\n\n'
            reply = httpx.Response(500 if len(calls) == 1 else 200,
                headers={"content-type": "text/event-stream", "x-request-id": f"vendor-{len(calls)}"}, text=text)
            replies.append(reply)
            return reply

        config = ProviderConnection(provider="deepseek", provider_id=1, version=0, timeout_seconds=2,
            base_url="https://api.deepseek.com", api_key=SecretStr("synthetic-key"))
        route = dict(id=7, model_code="primary", provider_code="deepseek", fallback_snapshot={"resource_id": 12})
        self.request.cookies = {}
        self.request.app.state.settings = SimpleNamespace(environment="test")
        self.request.app.state.internal_client = SimpleNamespace(get_browser_principal=AsyncMock(return_value=self.actor), business_mcp=AsyncMock(return_value={"tools": []}))
        body = CompletionInput(model="logical", messages=[dict(role="user", content="question")], max_tokens=16, stream=True)
        async with AsyncExitStack() as stack:
            http = await stack.enter_async_context(httpx.AsyncClient(transport=httpx.MockTransport(handle)))
            self.request.app.state.model_client = ModelClient(http)
            stack.enter_context(patch.object(chat, "reserve", new=AsyncMock(side_effect=[
                (3, config, route, {"routing": {}}), (5, config, {**route, "model_code": "backup"}, {"routing": {}})])))
            failure = stack.enter_context(patch.object(chat, "record_invocation_failure", new=AsyncMock()))
            settle = stack.enter_context(patch.object(chat, "settle_model_usage", new=AsyncMock()))
            await chat.execute_run(self.request, self.actor, 2, 1, 4, body)
        self.assertEqual([item["model"] for item in calls], ["primary", "backup"])
        self.assertTrue(all(reply.is_closed for reply in replies))
        self.assertEqual(failure.call_args.args[4].provider_request_id, "vendor-1")
        settle.assert_awaited_once()
        snapshots = [call.args[0].compile().params.get("price_snapshot") for call in self.db.execute.call_args_list
                     if call.args[0].is_update and call.args[0].table.name == chat.usage_attempt.name]
        self.assertEqual(snapshots[0]["routing"]["provider_request_id"], "vendor-2")

    async def test_run_snapshot_exposes_both_attempts_without_hiding_pending_primary(self):
        row = dict(id=2, conversation_id=1, assistant_message_id=4, status=3, model="logical", actual_model="backup",
                   cancel_requested=0, attempt_id=5, error_code="", error_message="", execution_trace=None, skill_snapshot=None)
        routing = dict(root_attempt_id="3", actual_deployment=dict(provider="deepseek", model="backup"),
                       fallback_reason="model_timeout")
        attempts = [dict(id=3, status=1, error_code="model_timeout", price_snapshot={"routing": {}},
                        prompt_tokens=0, completion_tokens=0, reserved_amount="0.2", cost_amount="0", currency=1),
                    dict(id=5, status=2, error_code="", price_snapshot={"routing": routing},
                        prompt_tokens=10, completion_tokens=2, reserved_amount="0.3", cost_amount="0.1", currency=1)]
        runs, usage = MagicMock(), MagicMock()
        runs.mappings.return_value.one_or_none.return_value = row
        usage.mappings.return_value.all.return_value = attempts
        self.db.execute.side_effect = [runs, usage]
        self.db.scalar.return_value = "answer"
        snapshot = await chat.run_snapshot(self.db, self.actor, 2)
        self.assertTrue(snapshot["fallback"])
        self.assertEqual(snapshot["root_attempt_id"], "3")
        self.assertEqual([item["id"] for item in snapshot["attempts"]], ["3", "5"])
        self.assertTrue(snapshot["attempts"][0]["pending"])
        self.assertIsNone(snapshot["attempts"][0]["cost_amount"])
        self.assertEqual(snapshot["usage"]["cost_amount"], "0.1")
        params = self.db.execute.call_args.args[0].compile().params
        self.assertEqual(params["user_id_1"], 201)
        self.assertEqual(params["request_key_1"][:2], [str(UUID(int=2)), str(uuid5(UUID(int=2), "fallback:1"))])
        self.assertEqual(len(set(params["request_key_1"])), 8)
