"""业务查询通过受控API执行；合成HTTP响应，不读取真实业务库"""

import copy
import json
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import httpx
from pydantic import SecretStr

from blm_ai_platform.mcp_gateway.business_api import api_tools
from blm_ai_platform.business_mcp.adapter import call_api_tool
from blm_ai_platform.mcp_gateway import business, business_sessions
from blm_ai_platform.shared.browser_auth import BrowserPrincipal
from blm_ai_platform.shared.errors import AppError


class BusinessApiTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.settings = SimpleNamespace(business_api_tools_file="", business_api_allowed_origins=[
            "https://ams-test.uparcel.cn", "https://wms-test.uparcel.cn", "https://oms-test.uparcel.cn"])
        self.settings.environment = "local"
        self.tools = {tool.name: tool for tool in api_tools(self.settings)}
        self.scope = dict(binding={"id": "301"}, source_changed=False, oms_owner_id="11")
        self.user = dict(id="301", status=0, ownerId="11")
        self.page = dict(total="45", current="2", size="20", rows=[
            dict(ownerId="11", ownerName="合成货主", privateField="must not reach model")])
        self.calls = []

    async def invoke(self, name="list_owners", arguments=None, scope=None, response=None):
        def handle(request):
            self.calls.append(request)
            user = self.user
            if user and request.headers["x-system-code"] == "OMS":
                user = {"hasProxyOwnerLogin": True, **user}
            data = {"user": user} if request.url.path == "/wms/user/getInfo" else self.page
            if "/base/dict/data/type/" in request.url.path:
                data = [dict(dictValue="1", dictLabel="示例状态")]
            return response or httpx.Response(200, json=dict(code=1, data=data))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            return await call_api_tool(client, self.settings, self.tools[name],
                {"page": 2} if arguments is None else arguments,
                self.scope if scope is None else scope, SecretStr("Bearer synthetic"))

    async def test_business_mcp_signed_call_and_catalog_recheck(self):
        from blm_ai_platform.business_mcp.app import app
        from blm_ai_platform.mcp_gateway.app import app as gateway
        from blm_ai_platform.mcp_gateway.routes import database
        from blm_ai_platform.shared.clients import InternalServiceClient
        from blm_ai_platform.shared.settings import ServiceSettings

        def settings(name, peer, outbound, inbound):
            return ServiceSettings(service_name=name, environment="test", storage_required=False,
                internal_targets={peer: dict(url=f"http://{peer}", secret=outbound * 4, scopes=[outbound])},
                trusted_callers={peer: dict(secret=inbound * 4, scopes=[inbound])})

        caller = settings("mcp-gateway", "business-mcp", "business:tools", "business:catalog:read")
        server = settings("business-mcp", "mcp-gateway", "business:catalog:read", "business:tools")
        tool = self.tools["list_owners"]
        async def upstream(request):
            self.calls.append(request)
            user = self.user
            if user and request.headers["x-system-code"] == "OMS":
                user = {"hasProxyOwnerLogin": True, **user}
            data = {"user": user} if request.url.path == "/wms/user/getInfo" else self.page
            return httpx.Response(200, json=dict(code=1, data=data))

        async with (
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as to_service,
            httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway)) as to_gateway,
            httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as external,
        ):
            client = InternalServiceClient(caller, to_service)
            with (
                patch.object(app, "state", SimpleNamespace(settings=server, business_http=external,
                    internal_client=InternalServiceClient(server, to_gateway))),
                patch.object(gateway, "state", SimpleNamespace(settings=caller)),
                patch.dict(gateway.dependency_overrides, {database: lambda: None}),
                patch.object(business, "active_api_tools", AsyncMock(return_value=list(self.tools.values()))) as catalog,
            ):
                path = "/internal/v1/mcp/ams"
                body = dict(jsonrpc="2.0", id=1, method="tools/list")
                denied = await to_service.post("http://business-mcp" + path, json=body)
                self.assertEqual(denied.status_code, 401)
                for system in ("ams", "wms", "oms"):
                    response = await client.business_request("business-mcp", "/internal/v1/mcp/" + system,
                        "business:tools", body, timeout=5)
                    self.assertEqual({t["name"] for t in response["result"]["tools"]},
                        {t.name for t in self.tools.values() if t.business_system.lower() == system})
                args = (client, tool, {"page": 2}, self.scope, SecretStr("Bearer synthetic"))
                result = await business.call_api_tool(*args)
                self.assertEqual(result["rows"][0]["ownerId"], "11")
                self.assertNotIn("privateField", str(result))
                self.assertEqual(len(self.calls), 2)
                self.page["rows"] = []
                for name, arguments in (("outbound_progress", {"order_no": "SYNTHETIC-001"}),
                                        ("oms_query_stock", {"sku_no": "SYNTHETIC-SKU", "page": 2})):
                    result = await business.call_api_tool(client, self.tools[name], arguments, self.scope, args[-1])
                    self.assertEqual(result["rows"], [])
                    self.assertTrue(str(self.calls[-1].url).startswith(self.tools[name].origin + "/"))
                for replacement in ([], [tool.model_copy(update={"title": "变更契约"})]):
                    catalog.return_value = replacement
                    with self.assertRaises(AppError) as error:
                        await business.call_api_tool(*args)
                    self.assertEqual(error.exception.code, "business_tool_changed")
                self.assertEqual(len(self.calls), 6)

    async def test_unavailable_business_mcp_does_not_retry_or_call_the_upstream(self):
        from blm_ai_platform.shared.clients import InternalServiceClient
        from blm_ai_platform.shared.settings import ServiceSettings

        settings = ServiceSettings(service_name="mcp-gateway", environment="test", storage_required=False,
            internal_targets={"business-mcp": dict(url="http://business-mcp", secret="test-only" * 4,
                scopes=["business:tools"])})
        def unavailable(request):
            self.calls.append(request.url.host)
            raise httpx.ConnectError("unavailable")

        async with httpx.AsyncClient(transport=httpx.MockTransport(unavailable)) as http:
            with self.assertRaises(AppError) as caught:
                await business.call_api_tool(InternalServiceClient(settings, http), self.tools["list_owners"],
                    {"page": 2}, self.scope, SecretStr("synthetic"))
        self.assertEqual(caught.exception.code, "business_mcp_unavailable")
        self.assertEqual(self.calls, ["business-mcp"])

    async def test_seeded_business_tools_use_expected_systems(self):
        self.assertEqual({name: tool.business_system for name, tool in self.tools.items()},
            dict(list_warehouses="AMS", list_owners="AMS", outbound_progress="WMS", oms_query_products="OMS",
                wms_inbound_progress="WMS", wms_query_stock="WMS", wms_query_stock_movements="WMS",
                wms_query_exceptions="WMS", wms_query_work_orders="WMS", oms_inbound_progress="OMS",
                oms_outbound_progress="OMS", oms_query_stock="OMS", wms_query_returns="WMS",
                oms_query_returns="OMS", wms_returns_by_tracking="WMS", wms_return_receipts="WMS",
                wms_return_window="WMS", wms_inbound_window="WMS", wms_outbound_window="WMS",
                wms_exception_window="WMS", wms_inbound_status_counts="WMS", wms_outbound_status_counts="WMS"))
        self.assertTrue(all(tool.readonly_confirmed for tool in self.tools.values()))

    async def test_return_lookup_and_receipt_projection(self):
        for name, arg, field in (("oms_query_returns", "return_no", "returnNoList"),
                                 ("wms_returns_by_tracking", "tracking_no", "trackNoList")):
            await self.invoke(name, {arg: "R1", "page": 2})
            self.assertEqual(json.loads(self.calls[-1].content), {field: ["R1"], "hasImages": False})
        self.page["rows"] = [dict(returnNo="R1", attachmentList=[
            dict(type=1, attachType=7, fileId=10), dict(type=2, attachType=7, fileId="11", fileUrl="private"),
            dict(type="2", attachType=8, fileId=12, fileContent="private")])]
        result = await self.invoke("wms_return_receipts", dict(return_no="R1", page=2))
        self.assertTrue(json.loads(self.calls[-1].content)["hasImages"])
        self.assertEqual(result["rows"], [dict(returnNo="R1", media_refs=[
            dict(file_id="11", kind="photo"), dict(file_id="12", kind="video")])])

    async def test_return_blank_number_never_dispatches(self):
        for name in ("wms_query_returns", "oms_query_returns", "wms_returns_by_tracking", "wms_return_receipts"):
            key = "tracking_no" if name == "wms_returns_by_tracking" else "return_no"
            with self.subTest(name=name), self.assertRaises(AppError) as exc:
                await self.invoke(name, {key: "   "})
            self.assertEqual(exc.exception.code, "business_number_invalid")
        self.assertEqual(self.calls, [])

    async def test_return_evidence_requires_one_matching_row_and_expires_on_failure(self):
        cache = {}
        redis = SimpleNamespace(set=AsyncMock(side_effect=lambda k, v, ex: cache.update({k: v})),
                                delete=AsyncMock(side_effect=lambda k: cache.pop(k, None)))
        storage = SimpleNamespace(redis=redis, redis_key=lambda key: key)
        request = SimpleNamespace(headers={}, app=SimpleNamespace(state=SimpleNamespace(
            settings=self.settings, storage=storage, internal_client=None)))
        actor = BrowserPrincipal(id="201", username="fixture", display_name="fixture", admin=True,
                                 permissions=["*"], resource_access=[])
        db = SimpleNamespace(commit=AsyncMock())
        scope = dict(self.scope, version=1, source_digest="fixture", proxy_owners=["11", "12"])
        row = dict(returnNo="R1", ownerId="12", trackNo="T1")
        page = dict(rows=[row], total=1, current=1, has_more=False)

        async def query(name="wms_query_returns"):
            args = dict(tracking_no="T1") if name == "wms_returns_by_tracking" else dict(return_no="R1")
            return await business.execute_business_tool(request, db, actor, self.tools[name], args, agent_run=42)

        with (
            patch.object(business, "effective_scope", AsyncMock(return_value=scope)),
            patch.object(business, "authorized_token", AsyncMock(return_value=SecretStr("synthetic"))),
            patch.object(business, "audit_action", AsyncMock()),
            patch.object(business, "call_api_tool", AsyncMock()) as api,
        ):
            for change in [dict(total=21, current=2), dict(rows=[dict(row, ownerId="0")]),
                           dict(rows=[row, row], total=2), dict(rows=[], total=0)]:
                api.return_value = page
                await query()
                self.assertEqual(list(cache.values()), ["12"])
                api.return_value = dict(page, **change)
                await query()
                self.assertFalse(cache)
            api.return_value = page
            await query("wms_returns_by_tracking")
            self.assertFalse(cache)
            await query()
            api.side_effect = TimeoutError()
            with self.assertRaises(AppError) as exc:
                await query()
            self.assertEqual(exc.exception.code, "business_api_timeout")
            self.assertFalse(cache)
            api.side_effect = None
            for name in ("wms_returns_by_tracking", "wms_return_receipts", "wms_query_returns"):
                api.return_value = dict(page, rows=[row, dict(row, returnNo="R2", trackNo="T2")])
                with self.assertRaises(AppError) as exc:
                    await query(name)
                self.assertEqual(exc.exception.code, "return_number_mismatch")
                self.assertFalse(cache)

    async def test_scoped_windows_and_groups(self):
        args = dict(warehouse_id="1", owner_id="11", start_time="2026-12-01 00:00:00", end_time="2026-12-02 23:59:59")
        scope = dict(self.scope, owners=[dict(id="11")], warehouses=[dict(id="1")])
        for change in (dict(owner_id="12"), dict(warehouse_id="2"), dict(start_time="2026-12-05 00:00:00")):
            with self.assertRaises(AppError):
                await self.invoke("wms_inbound_window", dict(args, **change), scope)
        self.assertEqual(self.calls, [])
        self.page["rows"] = []
        for kind in ("inbound", "outbound", "return", "exception"):
            await self.invoke(f"wms_{kind}_window", dict(args, page=2), scope)
            request = self.calls[-1]
            if kind == "exception":
                self.assertEqual(request.url.params["ownerIds"], "11")
            else:
                body = json.loads(request.content)
                self.assertEqual(body["warehouseIdList"], ["1"])
                self.assertEqual(body["ownerIdList"], ["11"])
                self.assertEqual(body["createDateBegin" if kind == "inbound" else "createStartTime"], args["start_time"])
        self.page["rows"] = [dict(warehouseId=1, ownerId="12")]
        with self.assertRaisesRegex(AppError, "business_scope_mismatch"):
            await self.invoke("wms_outbound_window", dict(args, page=2), scope)
        self.page["rows"] = [dict(warehouseId=1, ownerId="11", orderNo="order", optStatus=1)]
        page = await self.invoke("wms_outbound_window", dict(args, page=2), scope)
        self.assertEqual(page["rows"][0]["orderNo"], "order")
        self.assertEqual(page["rows"][0]["optStatusLabel"], "示例状态")
        self.page = [dict(optStatus="2", count="41", privateField="hidden")]
        for kind in ("inbound", "outbound"):
            result = await self.invoke(f"wms_{kind}_status_counts", args, scope)
            self.assertEqual(result, dict(groups=[dict(optStatus="2", count=41)]))
            self.assertTrue(self.calls[-1].url.path.endswith("/groupByOptStatus"))
        self.page = [dict(optStatus="2", count=-1)]
        with self.assertRaises(AppError):
            await self.invoke("wms_outbound_status_counts", args, scope)

    async def test_owner_api_pagination_and_field_allowlist_replace_direct_sql(self):
        result = await self.invoke()
        self.assertEqual(result["rows"], [dict(ownerId="11", ownerName="合成货主")])
        self.assertEqual((result["total"], result["current"], result["returned"], result["next_page"]), (45, 2, 1, 3))
        request = self.calls[-1]
        self.assertEqual(request.url.host, "ams-test.uparcel.cn")
        self.assertEqual(dict(request.url.params), dict(pageNum="2", pageSize="20"))
        self.assertEqual(request.headers["authorization"], "Bearer synthetic")
        self.assertEqual(request.headers["x-system-code"], "AMS")

    async def test_warehouse_page_two_uses_fresh_api_call(self):
        self.page["rows"] = [dict(warehouseId="21", warehouseName="合成仓库")]
        await self.invoke("list_warehouses")
        await self.invoke("list_warehouses")
        self.assertEqual([r.url.path for r in self.calls], ["/wms/user/getInfo",
            "/wms/warehouse/getPageByUser", "/wms/user/getInfo", "/wms/warehouse/getPageByUser"])
        self.assertEqual(dict(self.calls[-1].url.params), dict(userId="301", pageNum="2", pageSize="20"))

    async def test_warehouse_user_id_comes_only_from_verified_binding(self):
        self.user = dict(id="302", status=0)
        await self.invoke("list_warehouses", scope=dict(binding={"id": "302"}, source_changed=False))
        self.assertEqual(self.calls[-1].url.params["userId"], "302")
        self.calls.clear()
        with self.assertRaises(AppError):
            await self.invoke("list_warehouses", {"page": 1, "userId": "301"})
        self.assertEqual(self.calls, [])

    async def test_oms_rejects_wrong_owner_and_non_proxy_before_query(self):
        for changes in (dict(ownerId="0"), dict(ownerId="22"), dict(ownerId="11", hasProxyOwnerLogin=False)):
            self.user.update(changes)
            self.calls.clear()
            with self.assertRaises(AppError):
                await self.invoke("oms_query_products")
            self.assertEqual(len(self.calls), 1)

    async def test_oms_rejects_foreign_rows(self):
        self.page["rows"] = [dict(ownerId="22")]
        with self.assertRaises(AppError) as caught:
            await self.invoke("oms_query_products")
        self.assertEqual(caught.exception.code, "oms_owner_mismatch")

    async def test_oms_identity_uses_ams_with_oms_system_then_oms_query(self):
        await self.invoke("oms_query_products")
        self.assertEqual([r.url.host for r in self.calls], ["ams-test.uparcel.cn", "oms-test.uparcel.cn"])
        self.assertTrue(all(r.headers["x-system-code"] == "OMS" for r in self.calls))

    async def test_outbound_exact_number_uses_post_body(self):
        self.page["rows"] = []
        result = await self.invoke("outbound_progress", {"order_no": "SYNTHETIC-001"})
        request = self.calls[-1]
        self.assertEqual(request.method, "POST")
        self.assertEqual(request.url.host, "wms-test.uparcel.cn")
        self.assertEqual(json.loads(request.content), dict(orderNos=["SYNTHETIC-001"]))
        self.assertEqual(result["rows"], [])

    async def test_unbound_or_changed_binding_stops_before_http(self):
        for scope in (dict(self.scope, binding=None), dict(self.scope, source_changed=True)):
            with self.subTest(scope=scope), self.assertRaises(AppError) as caught:
                await self.invoke(scope=scope)
            self.assertEqual(caught.exception.code, "business_binding_required")
        self.assertEqual(self.calls, [])

    async def test_invalid_model_parameters_cannot_override_scope_or_host(self):
        for arguments in ({"page": 0}, {"page": True}, {"page": 1, "ownerId": "999"},
                {"page": 1, "origin": "http://localhost"}):
            with self.subTest(arguments=arguments), self.assertRaises(AppError):
                await self.invoke(arguments=arguments)
        self.assertEqual(self.calls, [])

    async def test_changed_disabled_missing_or_proxy_user_blocks_query(self):
        for user in (dict(id="999", status=0), dict(id="301", status=1), None,
                dict(id="301", status=0, hasProxyOwnerLogin=True)):
            self.user = user
            self.calls.clear()
            with self.subTest(user=user), self.assertRaises(AppError) as caught:
                await self.invoke()
            self.assertEqual(caught.exception.code, "business_api_identity_mismatch")
            self.assertEqual(len(self.calls), 1)

    async def test_identity_revocation_is_rechecked_without_cached_preview(self):
        await self.invoke()
        self.user["status"] = 1
        with self.assertRaises(AppError):
            await self.invoke()
        self.assertEqual(len(self.calls), 3)

    async def test_pagination_mismatch_or_invalid_counts_rejected(self):
        original = copy.deepcopy(self.page)
        for change in (dict(current=1), dict(size=100), dict(total=True), dict(total="-1"),
                dict(current="2.0"), dict(rows=[{}] * 21)):
            self.page = {**original, **change}
            with self.subTest(change=change), self.assertRaises(AppError):
                await self.invoke()

    async def test_empty_page_has_no_next_page(self):
        self.page = dict(total="0", current="1", size="20", rows=[])
        result = await self.invoke(arguments={})
        self.assertEqual(result["returned"], 0)
        self.assertFalse(result["has_more"])
        self.assertIsNone(result["next_page"])

    async def test_api_denial_redirect_and_invalid_json_do_not_retry(self):
        for response, code in ((httpx.Response(403), "business_api_denied"),
                (httpx.Response(302, headers={"location": "https://example.org"}), "business_api_unavailable"),
                (httpx.Response(200, text="bad"), "business_api_response_invalid")):
            self.calls.clear()
            with self.subTest(code=code), self.assertRaises(AppError) as caught:
                await self.invoke(response=response)
            self.assertEqual(caught.exception.code, code)
            self.assertEqual(len(self.calls), 1)

    async def test_mcp_discovery_is_partitioned_by_business_system(self):
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(settings=self.settings)))
        for system, names in (("ams", {"list_owners", "list_warehouses"}),
                ("wms", {"outbound_progress", "wms_inbound_progress", "wms_query_stock",
                    "wms_query_stock_movements", "wms_query_exceptions", "wms_query_work_orders", "wms_query_returns",
                    "wms_returns_by_tracking", "wms_return_receipts", "wms_return_window", "wms_inbound_window",
                    "wms_outbound_window", "wms_exception_window", "wms_inbound_status_counts", "wms_outbound_status_counts"}),
                ("oms", {"oms_query_products", "oms_inbound_progress", "oms_outbound_progress", "oms_query_stock", "oms_query_returns"})):
            result = await business.business_rpc(business.BusinessRpcInput(jsonrpc="2.0", id=1, method="tools/list"),
                BrowserPrincipal(id="201", username="fixture", display_name="fixture", admin=False, permissions=["tool:*", "credential:use"],
                    resource_access=[dict(resource_type="connector", resource_id=str(value), action="use_credential", environment=1) for value in (1,2,3)]),
                SimpleNamespace(scalar=AsyncMock(return_value="20261229_0033")), request, system)
            self.assertEqual({tool["name"] for tool in result["result"]["tools"]}, names)

    async def test_mcp_cross_system_call_cannot_reach_binding_or_business_api(self):
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(settings=self.settings)))
        with patch.object(business, "effective_scope", new=AsyncMock()) as scope:
            result = await business.business_rpc(business.BusinessRpcInput(jsonrpc="2.0", id=1,
                method="tools/call", params=dict(name="list_owners", arguments={})), None, SimpleNamespace(scalar=AsyncMock(return_value="20261229_0033")), request, "oms")
        self.assertEqual(result["error"]["code"], -32602)
        scope.assert_not_awaited()

    async def test_agent_order_owner_matched_only_in_same_run(self):
        cache = {}
        redis = SimpleNamespace(get=AsyncMock(side_effect=cache.get),
            set=AsyncMock(side_effect=lambda k, v, ex: cache.update({k: v})))
        storage = SimpleNamespace(redis=redis, redis_key=lambda k: k)
        request = SimpleNamespace(headers={}, app=SimpleNamespace(state=SimpleNamespace(
            settings=self.settings, storage=storage, internal_client=None, mcp_http=None)))
        actor = BrowserPrincipal(id="201", username="fixture", display_name="fixture", admin=True,
            permissions=["tool:outbound_progress:call", "tool:oms_outbound_progress:call", "credential:use"],
            resource_access=[dict(resource_type="connector", resource_id=i, action="use_credential", environment=1)
                for i in ("2", "3")])
        scope = dict(binding={"id": "301"}, source_changed=False, version=1, source_digest="fixture",
            proxy_owners=["11", "12"])
        db = SimpleNamespace(commit=AsyncMock())
        with (
            patch.object(business, "effective_scope", new=AsyncMock(return_value=scope)),
            patch.object(business, "authorized_token", new=AsyncMock(return_value=SecretStr("Bearer operator"))),
            patch.object(business_sessions, "api_request", new=AsyncMock(side_effect=[
                dict(user=dict(id=301, status=0)), dict(ownerId=12, tokenPrefix="Bearer", expireIn=60, accessToken="proxy")])),
            patch.object(business, "call_api_tool", new=AsyncMock(return_value=dict(
                rows=[dict(orderNo="ORDER", ownerId="12")]))) as query,
            patch.object(business, "audit_action", new=AsyncMock()) as audit,
        ):
            for name in ("outbound_progress", "oms_outbound_progress"):
                await business.execute_business_tool(request, db, actor, self.tools[name], dict(order_no="ORDER"), agent_run=42)
            self.assertEqual(query.call_args.args[3]["binding"]["id"], "301")
            self.assertEqual(audit.call_args.args[-1]["owner_id"], "12")
            with self.assertRaises(AppError) as caught:
                await business.execute_business_tool(request, db, actor, self.tools["oms_outbound_progress"],
                    dict(order_no="ORDER"), agent_run=43)
            self.assertEqual(caught.exception.code, "oms_selection_required")
            self.assertEqual(query.await_count, 2)

    async def test_mcp_business_error_is_audited_without_raw_arguments_or_credentials(self):
        request = SimpleNamespace(headers={"X-Chat-Run": "22", "X-Chat-Conversation": "33"},
                                  app=SimpleNamespace(state=SimpleNamespace(settings=self.settings)))
        actor = BrowserPrincipal(id="201", username="fixture", display_name="fixture", admin=True,
            permissions=["tool:outbound_progress:call", "credential:use"], resource_access=[
                dict(resource_type="connector", resource_id="2", action="use_credential", environment=1)])
        db = SimpleNamespace(commit=AsyncMock(), scalar=AsyncMock(return_value="20261229_0033"))
        with patch.object(business, "effective_scope", new=AsyncMock(return_value=self.scope)), \
                patch.object(business, "authorized_token", new=AsyncMock(side_effect=AppError(
                    403, "business_authorization_required", "授权已过期"))), \
                patch.object(business, "call_api_tool", new=AsyncMock()) as query, \
                patch.object(business, "audit_action", new=AsyncMock()) as audit:
            result = await business.business_rpc(business.BusinessRpcInput(jsonrpc="2.0", id=1,
                method="tools/call", params=dict(name="outbound_progress", arguments=dict(order_no="PRIVATE-SYNTHETIC"))),
                actor, db, request)
        self.assertTrue(result["result"]["isError"])
        query.assert_not_awaited()
        self.assertEqual(audit.call_args.args[-1]["error_code"], "business_authorization_required")
        details = audit.call_args.args[-1]
        self.assertEqual((details["source"], details["run_id"], details["conversation_id"]), ("chat", "22", "33"))
        self.assertGreaterEqual(details["elapsed_ms"], 0)
        self.assertNotIn("PRIVATE-SYNTHETIC", str(audit.call_args))
        db.commit.assert_awaited_once()

    async def test_agent_failure_is_audited_and_still_raises(self):
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(settings=self.settings)))
        actor = BrowserPrincipal(id="201", username="fixture", display_name="fixture", admin=False)
        db = SimpleNamespace(commit=AsyncMock())
        with patch.object(business, "audit_action", new=AsyncMock()) as audit:
            with self.assertRaisesRegex(AppError, "permission_denied"):
                await business.execute_business_tool(request, db, actor, self.tools["outbound_progress"],
                    {"order_no": "PRIVATE-SYNTHETIC", "unsafe": "hidden"}, agent_run=99)
        action, target, details = audit.call_args.args[-3:]
        self.assertEqual((action, target, details["status"]), ("agent:tool:call", 99, "rejected"))
        self.assertEqual(details["argument_names"], ["order_no"])
        self.assertNotIn("PRIVATE-SYNTHETIC", str(details))
        db.commit.assert_awaited_once()

    async def test_missing_binding_and_expired_authorization_fail_closed(self):
        actor = SimpleNamespace(id="201")
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
        for scope in (dict(self.scope, binding=None), dict(self.scope, source_changed=True)):
            with self.subTest(scope=scope), self.assertRaises(AppError) as caught:
                await business_sessions.authorized_token(request, actor, scope)
            self.assertEqual(caught.exception.code, "business_binding_required")
        with patch.object(business_sessions, "session_status", new=AsyncMock(return_value=dict(status="expired"))):
            with self.assertRaises(AppError) as caught:
                await business_sessions.authorized_token(request, actor, self.scope)
        self.assertEqual(caught.exception.code, "business_authorization_required")

    async def test_two_authorized_accounts_keep_their_business_api_scopes_separate(self):
        def handle(request):
            account = request.headers["authorization"].removeprefix("Bearer ")
            data = dict(user=dict(id=account, status=0)) if request.url.path == "/wms/user/getInfo" else dict(
                total=1, current=1, size=20, rows=[dict(ownerId=account, ownerName="合成货主" + account)])
            return httpx.Response(200, json=dict(code=1, data=data))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            results = []
            for account in ("301", "302", "301"):
                results.append(await call_api_tool(client, self.settings, self.tools["list_owners"], {},
                    dict(self.scope, binding=dict(id=account)), SecretStr("Bearer " + account)))
            self.assertEqual([result["rows"][0]["ownerId"] for result in results], ["301", "302", "301"])
            with self.assertRaises(AppError) as caught:
                await call_api_tool(client, self.settings, self.tools["list_owners"], {}, self.scope, SecretStr("Bearer 302"))
            self.assertEqual(caught.exception.code, "business_api_identity_mismatch")

    async def test_last_page_and_missing_status_labels_remain_explicit(self):
        self.page = dict(total=21, current=2, size=20, rows=[dict(ownerId="11")])
        result = await self.invoke()
        self.assertFalse(result["has_more"])
        self.assertIsNone(result["next_page"])
        self.page = dict(rows=[dict(orderNo="SYNTHETIC-001", optStatus=999)])
        def handle(request):
            if request.url.path == "/wms/user/getInfo":
                data = dict(user=self.user)
            elif request.method == "POST":
                data = self.page
            else:
                data = []
            return httpx.Response(200, json=dict(code=1, data=data))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            result = await call_api_tool(client, self.settings, self.tools["outbound_progress"],
                dict(order_no="SYNTHETIC-001"), self.scope, SecretStr("Bearer synthetic"))
        self.assertEqual(result["rows"][0]["optStatus"], 999)
        self.assertIsNone(result["rows"][0]["optStatusLabel"])

    async def test_business_network_timeout_and_oversized_body_are_not_retried(self):
        for failure, code in ((httpx.ReadTimeout("synthetic"), "business_api_unavailable"),
                (httpx.Response(200, content=b"x" * 1048577), "business_api_result_too_large")):
            calls = []
            def handle(request):
                calls.append(request)
                if isinstance(failure, Exception):
                    raise failure
                return failure
            async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
                with self.subTest(code=code), self.assertRaises(AppError) as caught:
                    await call_api_tool(client, self.settings, self.tools["list_owners"], {}, self.scope,
                        SecretStr("Bearer synthetic"))
            self.assertEqual(caught.exception.code, code)
            self.assertEqual(len(calls), 1)

    async def test_oms_stock_uses_exact_keyword_filter_and_url_pagination(self):
        self.page["rows"] = []
        await self.invoke("oms_query_stock", dict(sku_no="SYNTHETIC-SKU", page=2))
        request = self.calls[-1]
        self.assertEqual(json.loads(request.content), dict(tab=1, skuKeywordSearch=dict(
            keywordField="999", keywordIsLike=False, keywordList=["SYNTHETIC-SKU"])))
        self.assertEqual(dict(request.url.params), dict(pageNum="2", pageSize="20"))

    async def test_inbound_filter_remains_in_body_with_url_pagination(self):
        self.page["rows"] = []
        result = await self.invoke("wms_inbound_progress", dict(order_no="SYNTHETIC-IB", page=2))
        request = self.calls[-1]
        self.assertEqual(json.loads(request.content), dict(orderNos=["SYNTHETIC-IB"]))
        self.assertEqual(dict(request.url.params), dict(pageNum="2", pageSize="20"))
        self.assertEqual(result["current"], 2)
