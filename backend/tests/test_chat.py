"""私有Chat状态、幂等与后台执行回归；会话存储和厂商边界使用隔离替身"""

import asyncio
import hashlib
import json
from contextlib import ExitStack
from datetime import timedelta
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from blm_ai_platform.platform_gateway import chat
from blm_ai_platform.platform_gateway.invocation_schemas import CompletionInput
from blm_ai_platform.platform_gateway.model_client import ProviderStreamChunk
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
        self.current = dict(id=1, active_run_id=0, next_sequence=1, title="新对话")
        mock = patch.object(chat, "require_conversation", new=AsyncMock(return_value=self.current))
        self.require = mock.start()
        self.addCleanup(mock.stop)

    def body(self, **changes):
        return chat.RunInput.model_validate(dict(request_key=str(uuid4()), model="fixture", content="question", max_tokens=16, **changes))

    def query_results(self, previous=None, messages=()):
        previous_result, messages_result = MagicMock(), MagicMock()
        previous_result.mappings.return_value.one_or_none.return_value = previous
        messages_result.mappings.return_value.all.return_value = list(messages)
        self.db.execute.side_effect = [previous_result, messages_result] + [MagicMock()] * 10

    async def test_exact_retry_returns_existing_run_without_scheduling_or_writing(self):
        body = self.body()
        digest = hashlib.sha256(json.dumps(body.model_dump(mode="json"), sort_keys=True, ensure_ascii=False).encode()).hexdigest()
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
        completion = self.tasks.start_soon.call_args.args[-1]
        self.assertEqual([item.content for item in completion.messages], ["old question", "old answer", "question"])
        self.assertTrue(completion.stream)

    async def test_regeneration_reuses_last_user_message_and_excludes_old_answer(self):
        body = chat.RunInput(request_key=str(uuid4()), model="fixture", regenerate=True, max_tokens=16)
        self.query_results(messages=[dict(id=11, sequence=2, role=2, content="old answer"),
                                     dict(id=10, sequence=1, role=1, content="question")])
        await chat.submit_run(1, body, self.actor, self.db, self.request)
        completion = self.tasks.start_soon.call_args.args[-1]
        self.assertEqual([item.content for item in completion.messages], ["question"])
        updates = [call.args[0].compile().params for call in self.db.execute.call_args_list if call.args[0].is_update]
        self.assertEqual(updates[0]["in_context"], 0)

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
        for mode, expected in (("success", 3), ("incomplete", 4), ("stop", 5), ("stop_during_stream", 5), ("settlement_failure", 4)):
            with self.subTest(mode=mode), ExitStack() as stack:
                self.db.execute.reset_mock()
                self.db.scalar.side_effect = [0, 1] if mode == "stop_during_stream" else None
                self.db.scalar.return_value = 1 if mode == "stop" else 0

                async def chunks(*args):
                    if mode == "stop_during_stream":
                        await asyncio.sleep(2)
                    yield ProviderStreamChunk.model_validate(dict(choices=[dict(index=0, delta=dict(content="answer"), finish_reason="stop")],
                        usage=dict(prompt_tokens=10, completion_tokens=2, total_tokens=12)))
                    if mode == "incomplete":
                        raise AppError(502, "model_stream_incomplete", "fixture")

                self.request.app.state.model_client = SimpleNamespace(stream_messages=chunks)
                reserve = stack.enter_context(patch.object(chat, "reserve", new=AsyncMock(return_value=(3, None, dict(model_code="fixture"), {}))))
                settle = stack.enter_context(patch.object(chat, "settle_model_usage", new=AsyncMock(
                    side_effect=AppError(409, "reservation_inconsistent", "fixture") if mode == "settlement_failure" else None)))
                failure = stack.enter_context(patch.object(chat, "record_invocation_failure", new=AsyncMock()))
                body = CompletionInput(model="fixture", messages=[dict(role="user", content="question")], max_tokens=16, stream=True)
                await chat.execute_run(self.request, self.actor, 2, 1, 4, body)
                updates = [call.args[0].compile().params for call in self.db.execute.call_args_list if call.args[0].is_update]
                self.assertEqual(updates[-2]["status"], expected)
                self.assertEqual(updates[-3]["in_context"], 1 if mode == "success" else 0)
                self.assertEqual(updates[-1]["active_run_id"], 0)
                self.assertEqual(reserve.await_count, 0 if mode == "stop" else 1)
                self.assertEqual(settle.await_count, 1 if mode in {"success", "settlement_failure"} else 0)
                self.assertEqual(failure.await_count, 1 if mode in {"incomplete", "settlement_failure", "stop_during_stream"} else 0)
