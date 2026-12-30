"""动态工具发现、模型工具片段、权限复核及安全链路记录的隔离验收"""

import json
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

import httpx
from pydantic import SecretStr

from blm_ai_platform.platform_gateway.chat_tools import inventory_tool_choice, stream_round, tool_completion, tool_results
from blm_ai_platform.platform_gateway.invocation_schemas import CompletionInput
from blm_ai_platform.platform_gateway.model_client import ProviderConnection
from blm_ai_platform.shared.browser_auth import BrowserPrincipal
from blm_ai_platform.shared.errors import AppError


class ChatToolsTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.actor = BrowserPrincipal(id="201", username="fixture", display_name="fixture", admin=False)
        self.definition = dict(name="dynamic_query", title="动态查询", description="合成只读工具",
            inputSchema=dict(type="object", properties=dict(page=dict(type="integer")), additionalProperties=False),
            annotations=dict(readOnlyHint=True), _meta=dict(server_name="合成服务", business_system="OMS"))
        self.internal = SimpleNamespace(business_mcp=AsyncMock(return_value=dict(tools=[self.definition])),
            get_browser_principal=AsyncMock(return_value=self.actor))
        self.request = SimpleNamespace(cookies={"blm_session": "synthetic-cookie"},
            app=SimpleNamespace(state=SimpleNamespace(settings=SimpleNamespace(environment="test"),
                internal_client=self.internal)))
        self.body = CompletionInput(model="logical", messages=[dict(role="user", content="查询第2页")],
            max_tokens=64, stream=True)
        self.calls = [dict(id="call_1", type="function", function=dict(name="dynamic_query", arguments='{"page":2}'))]

    async def test_discovery_uses_actual_catalog_without_fixed_business_names(self):
        body, catalog = await tool_completion(self.request, self.body)
        self.assertEqual(body.tools[0]["function"]["name"], "dynamic_query")
        self.assertEqual(catalog["dynamic_query"]["_meta"]["business_system"], "OMS")
        self.assertIn("不自动翻页", body.messages[0]["content"])
        self.assertEqual(body.messages[-1]["content"], "查询第2页")

    def test_inventory_choice_requires_one_explicit_sku_and_authorized_tool(self):
        tools = [{"function": {"name": "wms_query_stock"}}, {"function": {"name": "oms_query_stock"}}]
        self.assertEqual(inventory_tool_choice("查 OMS SKU TEST-1 的库存", tools)["function"]["name"], "oms_query_stock")
        self.assertEqual(inventory_tool_choice("查 OMS SKU TEST-1 的库存", tools[:1]), "auto")
        for question in ("查 SKU 库存", "查 SKU TEST-1 的库存流水", "查 SKU TEST-1 和 TEST-2 的库存"):
            self.assertEqual(inventory_tool_choice(question, tools), "auto")

    async def test_skill_inherits_catalog_and_injects_instructions_without_granting_permissions(self):
        snapshot = dict(name="查询指引", tools=[], instructions="使用本轮工具事实回答")
        body, catalog = await tool_completion(self.request, self.body, snapshot)
        self.assertEqual(set(catalog), {"dynamic_query"})
        self.assertIn(snapshot["instructions"], body.messages[1]["content"])
        self.assertIn("业务权限", body.messages[1]["content"])

    async def test_skill_restricts_discovered_catalog(self):
        self.internal.business_mcp.return_value = dict(tools=[self.definition,
            {**self.definition, "name": "other_query"}])
        body, catalog = await tool_completion(self.request, self.body,
            dict(name="受限查询", tools=["dynamic_query"], instructions="查询"))
        self.assertEqual(set(catalog), {"dynamic_query"})
        self.assertEqual([item["function"]["name"] for item in body.tools], ["dynamic_query"])

    async def test_missing_skill_tool_rejected_before_model_execution(self):
        with self.assertRaises(AppError):
            await tool_completion(self.request, self.body,
                dict(name="受限查询", tools=["missing_query"], instructions="查询"))

    async def test_non_readonly_or_malformed_catalog_rejected(self):
        for tools in ([{**self.definition, "annotations": {"readOnlyHint": False}}], None, [{}],
                [{**self.definition, "annotations": None}], [{**self.definition, "annotations": []}],
                [{**self.definition, "_meta": None}]):
            self.internal.business_mcp.return_value = dict(tools=tools)
            with self.subTest(tools=tools), self.assertRaises(AppError):
                await tool_completion(self.request, self.body)

    async def test_non_object_discovery_response_is_a_controlled_error(self):
        for result in (None, [], "invalid"):
            self.internal.business_mcp.return_value = result
            with self.subTest(result=result), self.assertRaises(AppError) as caught:
                await tool_completion(self.request, self.body)
            self.assertEqual(caught.exception.code, "business_tool_response_invalid")

    async def test_malformed_result_records_failure_before_returning_to_model(self):
        body, catalog = await tool_completion(self.request, self.body)
        for result in (None, [], dict(isError=False, content=None)):
            self.internal.business_mcp.return_value = result
            record = AsyncMock(return_value="3")
            with self.subTest(result=result), self.assertRaises(AppError) as caught:
                await tool_results(self.request, self.actor, self.calls, body.tools, catalog, record, "2")
            self.assertEqual(caught.exception.code, "business_tool_response_invalid")
            self.assertEqual(record.call_args.kwargs["status"], "failed")

    async def test_result_returns_to_model_but_trace_only_contains_metadata(self):
        body, catalog = await tool_completion(self.request, self.body)
        result = dict(isError=False, content=[dict(type="text", text="private result")],
            structuredContent=dict(total=45, current=2, returned=20, has_more=True, next_page=3, rows=["private result"]))
        self.internal.business_mcp.return_value = result
        record = AsyncMock(return_value="3")
        messages = await tool_results(self.request, self.actor, self.calls, body.tools, catalog, record, "2")
        self.assertIn("private result", messages[0]["content"])
        self.assertEqual(messages[0]["tool_call_id"], "call_1")
        self.assertEqual(self.internal.business_mcp.call_args.args[2],
            dict(name="dynamic_query", arguments=dict(page=2)))
        self.assertEqual(record.call_args_list[0].kwargs["parent_id"], "2")
        self.assertEqual(record.call_args.kwargs["current"], 2)
        self.assertNotIn("private result", str(record.call_args_list))
        self.assertNotIn("synthetic-cookie", str(record.call_args_list))

    async def test_identity_change_prevents_tool_dispatch(self):
        body, catalog = await tool_completion(self.request, self.body)
        self.internal.business_mcp.reset_mock()
        self.internal.get_browser_principal.return_value = self.actor.model_copy(update={"id": "202"})
        with self.assertRaises(AppError) as caught:
            await tool_results(self.request, self.actor, self.calls, body.tools, catalog, AsyncMock(), "2")
        self.assertEqual(caught.exception.code, "login_required")
        self.internal.business_mcp.assert_not_awaited()

    async def test_unknown_tool_or_invalid_json_rejected_before_any_execution(self):
        body, catalog = await tool_completion(self.request, self.body)
        self.internal.business_mcp.reset_mock()
        for function in (dict(name="not_allowed", arguments="{}"),
                dict(name="dynamic_query", arguments="[1]"), dict(name="dynamic_query", arguments="{")):
            with self.subTest(function=function), self.assertRaises(AppError):
                await tool_results(self.request, self.actor, [dict(self.calls[0], function=function)],
                    body.tools, catalog, AsyncMock(), "2")
        self.internal.business_mcp.assert_not_awaited()

    async def test_business_error_is_visible_to_model_and_marked_failed(self):
        body, catalog = await tool_completion(self.request, self.body)
        self.internal.business_mcp.return_value = dict(isError=True, content=[dict(type="text", text="授权已过期")])
        record = AsyncMock(return_value="3")
        result = await tool_results(self.request, self.actor, self.calls, body.tools, catalog, record, "2")
        self.assertIn("授权已过期", result[0]["content"])
        self.assertEqual(record.call_args.kwargs["status"], "failed")

    async def streamed(self, complete=True):
        body, _ = await tool_completion(self.request, self.body)
        values = [dict(choices=[dict(index=0, delta=dict(tool_calls=[dict(index=0, id="call_1", type="function",
            function=dict(name="dynamic_query", arguments='{"page":'))]))]),
            dict(choices=[dict(index=0, delta=dict(tool_calls=[dict(index=0, function=dict(arguments="2}"))]),
                finish_reason="tool_calls")]),
            dict(choices=[], usage=dict(prompt_tokens=10, completion_tokens=5, total_tokens=15))]
        wire = "".join("data: " + json.dumps(value) + "\n\n" for value in values)
        if complete:
            wire += "data: [DONE]\n\n"
        config = ProviderConnection(provider="deepseek", provider_id=1, version=0, timeout_seconds=2,
            base_url="https://api.deepseek.com", api_key=SecretStr("synthetic-key"))
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200,
                headers={"content-type": "text/event-stream"}, text=wire))) as client:
            async for chunk in stream_round(client, config, body, dict(model_code="synthetic", provider_code="deepseek", system_prompt="")):
                yield chunk

    async def test_fragmented_tool_call_delivered_only_after_done(self):
        chunks = [chunk async for chunk in self.streamed()]
        self.assertTrue(all(chunk.calls is None for chunk in chunks[:-1]))
        self.assertEqual(chunks[-1].calls, self.calls)
        self.assertTrue(any(chunk.usage and chunk.usage.total_tokens == 15 for chunk in chunks))

    async def test_truncated_provider_stream_never_delivers_tool_call(self):
        delivered = []
        with self.assertRaises(AppError):
            async for chunk in self.streamed(complete=False):
                if chunk.calls is not None:
                    delivered.append(chunk.calls)
        self.assertEqual(delivered, [])
