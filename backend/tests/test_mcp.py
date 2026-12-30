"""通用MCP闭环隔离回归；数据库与远程服务均为替身，不访问业务环境。"""

import asyncio
from contextlib import asynccontextmanager
import copy
import hashlib
import json
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import httpx
from pydantic import SecretStr, ValidationError
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker

from test_model_access import AccessMySQLFixture
from blm_ai_platform.mcp_gateway import routes, transport
from blm_ai_platform.mcp_gateway.business_api import active_api_tools
from blm_ai_platform.mcp_gateway.models import builtin_catalog, builtin_tool_config
from blm_ai_platform.mcp_gateway.schemas import CallInput, PublishInput, ServerDeleteInput, ServerEditInput, ServerInput, VersionInput
from blm_ai_platform.shared.tool_schema import encoded, schema_check, validate_value
from blm_ai_platform.platform_gateway import mcp as entry
from blm_ai_platform.shared.app_factory import create_service_app
from blm_ai_platform.shared.browser_auth import BrowserPrincipal
from blm_ai_platform.shared.db.connection import create_mysql_engine
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.settings import ServiceSettings
from blm_ai_platform.shared.service_auth import issue_service_token


INPUT = dict(type="object", properties=dict(query=dict(type="string", minLength=1, maxLength=50)),
             required=["query"], additionalProperties=False)
SNAPSHOT = dict(name="search_public", inputSchema=INPUT, annotations=dict(readOnlyHint=True, destructiveHint=False))
SOURCE = dict(id=10, endpoint="https://mcp.test/rpc", credential_ref="", environment=1, status=1, lock_version=0)


def actor(admin=False, **changes):
    return BrowserPrincipal(**dict(dict(id="201", username="fixture", display_name="fixture", admin=admin,
        department_id="20", role_ids=[4]), **changes))


def server_access(*actions, server_id="10"):
    return [dict(resource_type="mcp_server", resource_id=server_id, environment=1, action=action) for action in actions]


def settings(**changes):
    return ServiceSettings(**dict(dict(service_name="mcp-gateway", environment="test", storage_required=False,
        log_level="ERROR", mcp_allowed_origins=["https://mcp.test"]), **changes))


def db_fixture(previous=None):
    db = MagicMock()
    result = MagicMock()
    result.mappings.return_value.one_or_none.return_value = previous
    result.scalars.return_value.all.return_value = []
    db.execute = AsyncMock(return_value=result)
    db.scalar = AsyncMock(return_value=0)
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
    return db


def request_fixture():
    return SimpleNamespace(cookies={"blm_session": "c" * 43}, state=SimpleNamespace(
        request_context=SimpleNamespace(request_id="a" * 32, trace_id="b" * 32)),
        app=SimpleNamespace(state=SimpleNamespace(settings=settings(), mcp_http=object(),
            internal_client=SimpleNamespace(get_mcp_principal=AsyncMock(return_value=actor())))))


class SchemaTests(TestCase):
    def test_supported_nested_schema_accepts_valid_values(self):
        schema = dict(type="object", properties=dict(rows=dict(type="array", minItems=1, maxItems=2,
            items=dict(type="integer", minimum=0, maximum=10))), required=["rows"], additionalProperties=False)
        schema_check(schema)
        validate_value(dict(rows=[0, 10]), schema)

    def test_required_extra_fields_type_and_bounds_reject(self):
        for value in ({}, {"query": "x", "extra": 1}, {"query": 1}, {"query": ""}, {"query": "x" * 51}):
            with self.subTest(value=value), self.assertRaises(AppError):
                validate_value(value, INPUT)

    def test_boolean_is_not_integer_and_nonfinite_is_not_number(self):
        for value, schema in [(True, dict(type="integer")), (float("nan"), dict(type="number")),
                              (float("inf"), dict(type="number"))]:
            with self.subTest(value=value), self.assertRaises(AppError):
                validate_value(value, schema)

    def test_unsupported_schema_never_silently_passes(self):
        for schema in [dict(type="object"), dict(type="string", pattern="x"), dict(type=["string", "null"]),
                       dict(type="string", minimum=0), dict(type="array"), dict(type="integer", maximum=True),
                       dict(type="object", additionalProperties=False, required=["missing"]),
                       dict(type="string", **{"$ref": "https://external.test"})]:
            with self.subTest(schema=schema), self.assertRaises(AppError):
                schema_check(schema)

    def test_invalid_json_values_cannot_be_fingerprinted(self):
        for value in [float("nan"), float("inf"), "\ud800"]:
            with self.subTest(value=repr(value)), self.assertRaises(AppError):
                encoded(value)

    def test_request_models_reject_coercion_and_client_identity(self):
        for changes in [dict(environment=True), dict(environment="1"), dict(user_id="201"), dict(credential_ref="Bearer token")]:
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                ServerInput.model_validate(dict(dict(name="fixture", owner="owner", endpoint=SOURCE["endpoint"], environment=1), **changes))
        for confirmation in [False, 1, "true"]:
            with self.subTest(confirmation=confirmation), self.assertRaises(ValidationError):
                PublishInput.model_validate(dict(version=0, acl=dict(users=["201"]),
                    readonly_public_confirmed=confirmation, review_note="review evidence"))
        self.assertEqual(len(str(CallInput.model_validate(dict(request_key=str(uuid4()))).request_key)), 36)

    def test_tool_call_requires_capability_and_server_credential_access(self):
        row = dict(name=SNAPSHOT["name"], server_id=10, acl=dict(users=["201"]))
        permissions = ["tool:search_public:call", "credential:use"]
        access = server_access("use_credential")
        self.assertFalse(routes.allowed(row, actor(True, permissions=permissions, managed_department_ids=["20"])))
        for permission in permissions:
            with self.subTest(permission=permission):
                self.assertFalse(routes.allowed(row, actor(permissions=[permission], resource_access=access)))
        self.assertFalse(routes.allowed(row, actor(permissions=permissions, resource_access=access, environment=2)))
        self.assertTrue(routes.allowed(row, actor(permissions=permissions, resource_access=access)))

    def test_fixed_origin_and_credentials_policy(self):
        for endpoint in ["https://mcp.test.evil/rpc", "https://user:pass@mcp.test/rpc", "https://mcp.test/rpc?token=x",
                         "https://mcp.test/rpc#part", "http://127.0.0.1/rpc", "https://mcp.test:bad/rpc", "https://mcp.test/\nrpc"]:
            with self.subTest(endpoint=endpoint), self.assertRaises(AppError):
                transport.endpoint_headers(settings(), dict(SOURCE, endpoint=endpoint))
        with self.assertRaises(AppError):
            transport.endpoint_headers(settings(environment="production", storage_required=True,
                mcp_allowed_origins=["http://mcp.test"]), dict(SOURCE, endpoint="http://mcp.test/rpc"))
        with self.assertRaises(AppError):
            transport.endpoint_headers(settings(), dict(SOURCE, credential_ref="missing"))
        headers = transport.endpoint_headers(settings(mcp_server_tokens={"fixture": SecretStr("fixture-only")}),
            dict(SOURCE, credential_ref="fixture"))
        self.assertEqual(headers["Authorization"], "Bearer fixture-only")


class Chunks(httpx.AsyncByteStream):
    def __init__(self, chunks):
        self.chunks, self.closed = chunks, False

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk

    async def aclose(self):
        self.closed = True


class TransportTests(IsolatedAsyncioTestCase):
    async def run_rpc(self, handler, method="tools/list"):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await transport.rpc(client, SOURCE["endpoint"], {}, method)

    async def test_json_rpc_matches_dynamic_id(self):
        def handler(request):
            body = json.loads(request.content)
            return httpx.Response(200, json=dict(jsonrpc="2.0", id=body["id"], result=dict(tools=[])))
        self.assertEqual(await self.run_rpc(handler), (dict(tools=[]), None))

    async def test_sse_chunked_crlf_notifications_and_multiline_result_close_stream(self):
        streams = []
        def handler(request):
            key = json.loads(request.content)["id"]
            stream = Chunks([b': keepalive\r', b'\ndata: {"jsonrpc":"2.0","method":"notifications/progress"}\r',
                b'\n\r', b'\ndata: {"jsonrpc":"2.0",\r',
                ('\ndata: "id":"' + key + '","result":{"tools":[]}}\r').encode(), b'\n\r', b'\n'])
            streams.append(stream)
            return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, stream=stream)
        self.assertEqual(await self.run_rpc(handler), (dict(tools=[]), None))
        self.assertTrue(streams[0].closed)

    async def test_redirect_network_and_timeout_are_not_retried(self):
        for failure in [httpx.Response(302, headers={"Location": "https://other.test"}),
                        httpx.ConnectError("fixture"), httpx.ReadTimeout("fixture")]:
            calls = []
            def handler(request):
                calls.append(request)
                if isinstance(failure, Exception):
                    raise failure
                return failure
            with self.subTest(failure=type(failure).__name__), self.assertRaises(AppError):
                await self.run_rpc(handler)
            self.assertEqual(len(calls), 1)

    async def test_wrong_ids_server_requests_invalid_json_and_oversize_reject(self):
        for value in [dict(jsonrpc="2.0", id="wrong", result={}), dict(jsonrpc="2.0", id=7, method="sampling/createMessage"),
                      dict(jsonrpc="2.0", method="notifications/progress"), [1], None]:
            with self.subTest(value=value), self.assertRaises(AppError):
                await self.run_rpc(lambda request: httpx.Response(200, json=value))
        for data in [b'not-json', b'{"x":NaN}', b'x' * 262145]:
            with self.subTest(size=len(data)), self.assertRaises(AppError):
                await self.run_rpc(lambda request: httpx.Response(200, content=data, headers={"Content-Type": "application/json"}))

    async def test_session_initialization_headers_and_cleanup_on_business_error(self):
        seen = []
        def handler(request):
            body = json.loads(request.content) if request.content else {}
            seen.append((request, body))
            if request.method == "DELETE":
                return httpx.Response(204)
            if body["method"] == "notifications/initialized":
                return httpx.Response(202)
            return httpx.Response(200, headers={"Mcp-Session-Id": "fixture-session"}, json=dict(
                jsonrpc="2.0", id=body["id"], result=dict(protocolVersion="2025-11-25", capabilities=dict(tools={}))))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with self.assertRaisesRegex(RuntimeError, "business"):
                async with transport.connection(client, settings(), SOURCE) as headers:
                    self.assertEqual(headers["Mcp-Session-Id"], "fixture-session")
                    raise RuntimeError("business")
        self.assertEqual(len(seen), 3)
        self.assertNotIn("id", seen[1][1])
        self.assertEqual(seen[1][0].headers["MCP-Protocol-Version"], "2025-11-25")
        self.assertEqual(seen[2][0].method, "DELETE")

    async def test_unsupported_protocol_never_calls_tool(self):
        seen = []
        def handler(request):
            body = json.loads(request.content)
            seen.append(body["method"])
            return httpx.Response(200, json=dict(jsonrpc="2.0", id=body["id"], result=dict(protocolVersion="old", capabilities={})))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with self.assertRaises(AppError):
                async with transport.connection(client, settings(), SOURCE):
                    self.fail("unsupported session entered")
        self.assertEqual(seen, ["initialize"])

    async def test_discovery_pages_snapshot_fields_and_duplicate_name_rejection(self):
        seen = []
        def handler(request):
            body = json.loads(request.content)
            seen.append(body["params"])
            result = dict(tools=[dict(SNAPSHOT, privateToken="must-not-store")], nextCursor="page2") if len(seen) == 1 else dict(tools=[])
            return httpx.Response(200, json=dict(jsonrpc="2.0", id=body["id"], result=result))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            self.assertEqual(await transport.discover(client, SOURCE, {}), [SNAPSHOT])
        self.assertEqual(seen, [{}, dict(cursor="page2")])
        with patch.object(transport, "rpc", new=AsyncMock(return_value=(dict(tools=[SNAPSHOT, SNAPSHOT]), None))):
            with self.assertRaises(AppError):
                await transport.discover(None, SOURCE, {})


class DeletionTests(IsolatedAsyncioTestCase):
    async def test_service_deletion_uses_complete_preview_and_commits_service_and_tools_together(self):
        db = db_fixture(SOURCE)
        db.execute.return_value.all.return_value = [SimpleNamespace(id=11, name="lookup", lock_version=0),
            SimpleNamespace(id=12, name="lookup", lock_version=3)]
        owner = actor(permissions=["mcp:edit"], resource_access=server_access("edit"))
        preview = await routes.preview_server_deletion(10, owner, db)
        self.assertEqual([item["id"] for item in preview["tools"]], ["11", "12"])
        db.commit.assert_not_awaited()
        body = ServerDeleteInput(version=preview["version"], tools_digest=preview["tools_digest"])
        result = await routes.delete_server(10, body, owner, db, request_fixture())
        self.assertEqual(result, {"status": "deleted", "deleted_tool_count": 2})
        updates = [item.args[0] for item in db.execute.await_args_list if item.args[0].is_update]
        self.assertEqual([stmt.table.name for stmt in updates], [routes.tool.name, routes.server.name])
        self.assertTrue(all(stmt.compile().params["is_deleted"] == 1 for stmt in updates))
        db.commit.assert_awaited_once()

    async def test_service_deletion_refuses_stale_tool_list_and_foreign_service(self):
        db = db_fixture(SOURCE)
        db.execute.return_value.all.return_value = [SimpleNamespace(id=11, name="lookup", lock_version=0)]
        owner = actor(permissions=["mcp:edit"], resource_access=server_access("edit"))
        preview = await routes.preview_server_deletion(10, owner, db)
        db.execute.return_value.all.return_value.append(SimpleNamespace(id=12, name="extra", lock_version=0))
        body = ServerDeleteInput(version=preview["version"], tools_digest=preview["tools_digest"])
        with self.assertRaisesRegex(AppError, "mcp_server_tools_changed"):
            await routes.delete_server(10, body, owner, db, request_fixture())
        with self.assertRaisesRegex(AppError, "resource_access_denied"):
            await routes.preview_server_deletion(10, actor(permissions=["mcp:edit"], resource_access=server_access("edit", server_id="99")), db)
        self.assertFalse(any(item.args[0].is_update for item in db.execute.await_args_list))
        db.commit.assert_not_awaited()

    async def test_tool_deletion_only_marks_selected_tool_version(self):
        db = db_fixture(dict(id=11, server_id=10, lock_version=0))
        owner = actor(permissions=["mcp:publish"], resource_access=server_access("publish"))
        await routes.delete_tool(11, VersionInput(version=0), owner, db, request_fixture())
        [update] = [item.args[0] for item in db.execute.await_args_list if item.args[0].is_update]
        self.assertEqual(update.table.name, routes.tool.name)
        self.assertEqual(update.compile().params["is_deleted"], 1)
        self.assertIn(11, update.compile().params.values())
        db.commit.assert_awaited_once()


class McpDeletionMySQLTests(AccessMySQLFixture):
    @classmethod
    async def create_runtime_user(cls):
        await super().create_runtime_user()
        engine = create_mysql_engine(cls.root_settings.model_copy(update={"database": cls.database}))
        try:
            async with engine.begin() as db:
                for table, grants in ((routes.server, "SELECT, UPDATE"), (routes.tool, "SELECT, UPDATE"),
                    (routes.audit, "INSERT"), (builtin_catalog, "SELECT, UPDATE")):
                    await db.execute(sa.text(f"GRANT {grants} ON `{cls.database}`.`{table.name}` TO '{cls.runtime_user}'@'localhost'"))
        finally:
            await engine.dispose()

    async def asyncSetUp(self):
        self.root_engine = create_mysql_engine(self.root_settings.model_copy(update={"database": self.database}))
        self.engine = create_mysql_engine(self.root_settings.model_copy(update={"database": self.database,
            "username": self.runtime_user, "password": self.runtime_password}))
        self.addAsyncCleanup(self.root_engine.dispose)
        self.addAsyncCleanup(self.engine.dispose)

    async def test_edit_service_profiles_preserves_connection_and_checks_access_and_version(self):
        async with self.root_engine.begin() as db:
            await db.execute(routes.server.insert().values(id=45, name="原服务", endpoint=SOURCE["endpoint"]))
        sessions = async_sessionmaker(self.engine)
        request = request_fixture()
        body = ServerEditInput(version=0, name=" 新名称 ", owner="新负责人")
        editor = actor(permissions=["mcp:edit"], resource_access=server_access("edit", server_id="45"))
        admin = actor(admin=True, permissions=["mcp:edit", "mcp:read"])
        async with sessions() as db:
            with self.assertRaisesRegex(AppError, "mcp_builtin_admin_required"):
                await routes.edit_builtin_server("wms", body, editor, db, request)
            with self.assertRaisesRegex(AppError, "resource_access_denied"):
                await routes.edit_server(46, body, editor, db, request)
            await routes.edit_server(45, body, editor, db, request)
            await routes.edit_builtin_server("wms", body, admin, db, request)
            with self.assertRaisesRegex(AppError, "mcp_version_changed"):
                await routes.edit_builtin_server("wms", body, admin, db, request)
            with self.assertRaisesRegex(AppError, "mcp_version_changed"):
                await routes.edit_server(45, body, editor, db, request)
        async with sessions() as db:
            result = await routes.servers(admin, db, request, name="新名称")
            self.assertEqual([(i["business_system"], i["owner"], i["version"]) for i in result["items"]],
                             [("WMS", "新负责人", 1)])
            row = await routes.load(db, routes.server, 45)
            self.assertEqual((row["name"], row["owner"], row["endpoint"]), ("新名称", "新负责人", SOURCE["endpoint"]))
        async with self.root_engine.connect() as db:
            actions = await db.scalars(sa.select(routes.audit.c.action).where(routes.audit.c.action.in_(
                ["server:edit", "builtin_server:edit"])))
            self.assertCountEqual(actions.all(), ["server:edit", "builtin_server:edit"])
        for extra in ({"name": " "}, {"endpoint": SOURCE["endpoint"]}):
            with self.assertRaises(ValidationError):
                ServerEditInput.model_validate({**body.model_dump(), **extra})

    async def test_call_history_combines_sources_without_leaking_other_users_or_audit_details(self):
        async with self.root_engine.begin() as db:
            await db.execute(routes.call.insert().values(id=70, tool_id=44, user_id=201, request_id="manual", status=2))
            for key, action, user, details in (
                (70, "business:tool:call", 201, dict(tool="list_owners", status="succeeded", private="sensitive")),
                (71, "agent:tool:call", 201, dict(tool="list_owners", status="timeout")),
                (72, "business:tool:call", 201, dict(tool="list_owners", source="chat", returned=0, status="succeeded")),
                (73, "tool:denied", 201, dict(error_code="mcp_tool_denied")),
                (74, "business:tool:call", 202, dict(tool="list_owners", status="succeeded")),
                (75, "server:register", 201, {})):
                await db.execute(routes.audit.insert().values(id=key, action=action, create_user_id=user, target_id=44,
                    details=details, request_id="history-test"))
        async with async_sessionmaker(self.root_engine)() as db:
            result = await routes.calls(actor(), db)
            self.assertEqual(result["total"], 5)
            self.assertNotIn("sensitive", str(result))
            self.assertCountEqual([i["status"] for i in result["items"]], [2, 2, 5, 3, 4])
            scoped = await routes.calls(actor(), db, request_id="history-test", status=2)
            self.assertEqual(scoped["total"], 1)
            self.assertEqual(scoped["items"][0]["business_system"], "AMS")
            self.assertIsNone(scoped["items"][0]["elapsed_ms"])
            reader = actor(permissions=["log:metadata:read"], log_access=[dict(data_kind="metadata", users=["*"])])
            self.assertEqual((await routes.calls(reader, db, request_id="history-test"))["total"], 5)
            self.assertEqual((await routes.audits(reader, db, request_id="history-test"))["total"], 1)

    async def test_service_cascade_updates_only_confirmed_service_and_preserves_audit(self):
        async with self.root_engine.begin() as db:
            await db.execute(routes.server.insert(), [dict(id=10, name="删除试验"), dict(id=20, name="独立服务")])
            await db.execute(routes.tool.insert(), [dict(id=11, server_id=10, name="同名工具", snapshot_digest="a" * 64),
                dict(id=12, server_id=10, name="同名工具", snapshot_digest="b" * 64),
                dict(id=21, server_id=20, name="独立工具", snapshot_digest="c" * 64)])
        owner = actor(permissions=["mcp:edit"], resource_access=server_access("edit"))
        sessions = async_sessionmaker(self.engine)
        async with sessions() as db:
            preview = await routes.preview_server_deletion(10, owner, db)
        self.assertEqual([item["id"] for item in preview["tools"]], ["11", "12"])
        async with sessions() as db:
            result = await routes.delete_server(10, ServerDeleteInput(version=preview["version"],
                tools_digest=preview["tools_digest"]), owner, db, request_fixture())
        self.assertEqual(result["deleted_tool_count"], 2)
        async with self.root_engine.connect() as db:
            self.assertEqual(dict((await db.execute(sa.select(routes.server.c.id, routes.server.c.is_deleted)
                .where(routes.server.c.id.in_([10, 20])))).all()), {10: 1, 20: 0})
            self.assertEqual(dict((await db.execute(sa.select(routes.tool.c.id, routes.tool.c.is_deleted)
                .where(routes.tool.c.id.in_([11, 12, 21])))).all()), {11: 1, 12: 1, 21: 0})
            details = await db.scalar(sa.select(routes.audit.c.details).where(routes.audit.c.target_id == 10,
                routes.audit.c.action == "server:delete"))
            self.assertEqual(details["tool_ids"], ["11", "12"])


    async def test_database_catalog_change_and_builtin_deletions_are_visible_to_consumers(self):
        async with self.root_engine.begin() as db:
            await db.execute(builtin_tool_config.update().where(builtin_tool_config.c.name == "list_owners")
                .values(definition=sa.func.json_set(builtin_tool_config.c.definition, "$.title", "数据库货主查询")))
        admin = actor(admin=True, permissions=["mcp:edit", "mcp:publish"])
        request = request_fixture()
        sessions = async_sessionmaker(self.engine)
        async with sessions() as db:
            catalog = await active_api_tools(db, request.app.state.settings)
            self.assertEqual(len(catalog), 22)
            self.assertEqual(next(item.title for item in catalog if item.name == "list_owners"), "数据库货主查询")
            await routes.delete_builtin_tool("ams", "list_owners", VersionInput(version=0), admin, db, request)
        async with sessions() as db:
            preview = await routes.preview_builtin_server_deletion("ams", admin, db, request)
            self.assertEqual([item["id"] for item in preview["tools"]], ["list_warehouses"])
            result = await routes.delete_builtin_server("ams", ServerDeleteInput(version=preview["version"],
                tools_digest=preview["tools_digest"]), admin, db, request)
            self.assertEqual(result["deleted_tool_count"], 1)
        async with sessions() as db:
            catalog = await active_api_tools(db, request.app.state.settings)
            self.assertEqual(len(catalog), 20)
            self.assertTrue(all(item.business_system != "AMS" for item in catalog))


class LifecycleTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db, self.request = db_fixture(), request_fixture()
        self.actor = actor(True, permissions=["mcp:edit", "mcp:publish"], resource_access=server_access("publish"))
        self.real_state = routes.execution_state
        self.row = dict(id=11, server_id=10, name=SNAPSHOT["name"], snapshot=copy.deepcopy(SNAPSHOT),
            snapshot_digest=transport.digest(SOURCE, SNAPSHOT), status=1, lock_version=0, acl=dict(users=["201"]))
        self.source = dict(SOURCE)
        self.body = CallInput(request_key=uuid4(), arguments=dict(query="public fixture"))
        for name, replacement in {"execution_state": AsyncMock(side_effect=lambda *args: (self.row, self.source)),
                "discover": AsyncMock(side_effect=lambda *args: [self.row["snapshot"]]),
                "rpc": AsyncMock(return_value=(dict(content=[dict(type="text", text="public result")]), None))}.items():
            mocked = patch.object(routes, name, new=replacement)
            setattr(self, name, mocked.start())
            self.addCleanup(mocked.stop)
        @asynccontextmanager
        async def connection(*args):
            self.assertEqual(self.db.commit.await_count, 1)
            yield {}
        mocked = patch.object(routes, "connection", new=connection)
        mocked.start()
        self.addCleanup(mocked.stop)

    async def invoke(self):
        return await routes.invoke(11, self.body, actor(), self.db, self.request)

    def updates(self):
        return [item.args[0].compile().params for item in self.db.execute.call_args_list if item.args[0].is_update]

    async def test_success_commits_intent_before_remote_and_stores_only_metadata(self):
        result = await self.invoke()
        self.assertEqual(result["status"], 2)
        self.rpc.assert_awaited_once()
        self.assertEqual(self.updates()[-1]["status"], 2)
        for item in self.db.execute.call_args_list:
            statement = item.args[0]
            if statement.is_insert or statement.is_update:
                values = repr(statement.compile().params)
                self.assertNotIn("public fixture", values)
                self.assertNotIn("public result", values)

    async def test_same_key_returns_state_without_remote_execution(self):
        previous = dict(id=99, status=1, tool_id=11, arguments_digest=hashlib.sha256(encoded(self.body.arguments)).hexdigest())
        self.db = db_fixture(previous)
        self.assertEqual(await self.invoke(), dict(id="99", status=1, replayed=True, result=None))
        self.rpc.assert_not_awaited()
        self.discover.assert_not_awaited()
        self.db.commit.assert_not_awaited()

    async def test_same_key_other_arguments_rejected(self):
        self.db = db_fixture(dict(id=99, status=2, tool_id=11, arguments_digest="other"))
        with self.assertRaises(AppError) as caught:
            await self.invoke()
        self.assertEqual(caught.exception.code, "mcp_idempotency_conflict")
        self.rpc.assert_not_awaited()

    async def test_input_and_concurrency_rejections_make_no_remote_request(self):
        for arguments, active in [(dict(query="", extra=1), 0), (dict(query="x" * 17000), 0), (dict(query="x"), 4)]:
            self.db = db_fixture()
            self.db.scalar.return_value = active
            self.body = CallInput(request_key=uuid4(), arguments=arguments)
            with self.subTest(active=active), self.assertRaises(AppError):
                await self.invoke()
        self.discover.assert_not_awaited()
        self.rpc.assert_not_awaited()

    async def test_contract_drift_blocks_tools_call(self):
        self.discover.side_effect = None
        self.discover.return_value = [dict(SNAPSHOT, description="changed")]
        with self.assertRaises(AppError) as caught:
            await self.invoke()
        self.assertEqual(caught.exception.code, "mcp_tool_changed")
        self.rpc.assert_not_awaited()
        self.assertEqual(self.updates()[-1]["status"], 4)

    async def test_identity_change_before_send_blocks_execution(self):
        self.request.app.state.internal_client.get_mcp_principal.return_value = actor(id="202")
        with self.assertRaises(AppError) as caught:
            await self.invoke()
        self.assertEqual(caught.exception.code, "login_required")
        self.rpc.assert_not_awaited()

    async def test_server_version_changed_before_send_blocks_execution(self):
        self.execution_state.side_effect = [(self.row, self.source), (self.row, dict(self.source, lock_version=1))]
        with self.assertRaises(AppError) as caught:
            await self.invoke()
        self.assertEqual(caught.exception.code, "mcp_version_changed")
        self.rpc.assert_not_awaited()

    async def test_permission_revocation_before_send_blocks_execution(self):
        self.execution_state.side_effect = [(self.row, self.source), AppError(403, "mcp_tool_denied", "revoked")]
        with self.assertRaises(AppError):
            await self.invoke()
        self.rpc.assert_not_awaited()
        self.assertEqual(self.updates()[-1]["status"], 4)

    async def test_timeout_is_recorded_without_retry(self):
        self.rpc.side_effect = AppError(504, "mcp_timeout", "fixture")
        with self.assertRaises(AppError):
            await self.invoke()
        self.rpc.assert_awaited_once()
        self.assertEqual(self.updates()[-1]["status"], 5)

    async def test_cancel_records_unknown_execution_state(self):
        self.rpc.side_effect = asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await self.invoke()
        self.assertEqual(self.updates()[-1]["status"], 8)

    async def test_tool_error_and_invalid_result_are_not_returned(self):
        for result, status in [(dict(content=[], isError=True), 6),
                (dict(content=[dict(type="image", data="private")]), 7), (dict(content=[], isError=1), 7),
                (dict(content=[dict(type="text", text="x" * 65536)]), 7)]:
            self.db = db_fixture()
            self.rpc.return_value = (result, None)
            with self.subTest(result_type=status), self.assertRaises(AppError):
                await self.invoke()
            self.assertEqual(self.updates()[-1]["status"], status)

    async def test_empty_result_has_distinct_status(self):
        self.rpc.return_value = (dict(content=[]), None)
        self.assertEqual((await self.invoke())["status"], 3)

    async def test_output_schema_is_enforced(self):
        self.row["snapshot"]["outputSchema"] = INPUT
        self.row["snapshot_digest"] = transport.digest(SOURCE, self.row["snapshot"])
        with self.assertRaises(AppError) as caught:
            await self.invoke()
        self.assertEqual(caught.exception.code, "mcp_contract_error")

    async def test_registration_defaults_disabled_and_never_contacts_remote(self):
        await routes.register(ServerInput(name="fixture", owner="owner", endpoint=SOURCE["endpoint"], environment=1),
            self.actor, self.db, self.request)
        insert = self.db.execute.call_args_list[0].args[0]
        self.assertEqual(str(insert.table.c.status.server_default.arg), "0")
        self.db.commit.assert_awaited_once()
        self.discover.assert_not_awaited()

    async def test_employee_cannot_register_or_publish(self):
        with self.assertRaises(AppError):
            await routes.register(ServerInput(name="fixture", owner="owner", endpoint=SOURCE["endpoint"], environment=1),
                actor(), self.db, self.request)
        with self.assertRaises(AppError):
            await routes.publish(11, PublishInput(version=0, acl={}, readonly_public_confirmed=True,
                review_note="review evidence"), actor(), self.db, self.request)
        self.db.execute.assert_not_awaited()

    async def test_publishing_requires_readonly_closed_schema_no_legacy_acl_and_matching_version(self):
        body = PublishInput(version=0, acl={}, readonly_public_confirmed=True, review_note="review evidence")
        for changes, body_changes in [(dict(snapshot=dict(SNAPSHOT, annotations={})), {}),
                (dict(snapshot=dict(SNAPSHOT, inputSchema=dict(type="object"))), {}),
                ({}, dict(acl=dict(users=["201"]))), ({}, dict(version=1))]:
            row = dict(self.row, **changes)
            with patch.object(routes, "load", new=AsyncMock(side_effect=[row, self.source, row])):
                with self.subTest(changes=changes, body=body_changes), self.assertRaises(AppError):
                    await routes.publish(11, PublishInput.model_validate(dict(body.model_dump(), **body_changes)),
                        self.actor, self.db, self.request)
        self.db.commit.assert_not_awaited()
        with patch.object(routes, "load", new=AsyncMock(side_effect=[self.row, self.source, self.row])):
            await routes.publish(11, body, self.actor, self.db, self.request)
        self.assertEqual(self.updates()[-1]["status"], 1)

    async def test_readonly_state_lookup_scopes_to_employee_tool_and_key(self):
        self.db = db_fixture(dict(id=99, status=8))
        result = await routes.call_state(11, self.body.request_key, actor(), self.db)
        self.assertEqual(result, dict(id="99", status=8, replayed=True, result=None))
        params = self.db.execute.call_args.args[0].compile().params
        self.assertIn(201, params.values())
        self.assertIn(11, params.values())
        self.assertIn(str(self.body.request_key), params.values())
        self.db.commit.assert_not_awaited()
        self.rpc.assert_not_awaited()

    async def test_disabled_or_unpublished_or_ungranted_tools_block_execution(self):
        permissions = ["tool:search_public:call", "credential:use"]
        for tool_status, server_status, access in (
                (1, 1, []), (0, 1, server_access("use_credential")), (1, 0, server_access("use_credential"))):
            row = dict(self.row, status=tool_status)
            source = dict(self.source, status=server_status)
            with patch.object(routes, "load", new=AsyncMock(side_effect=[self.row,
                    source, row])):
                with self.subTest(tool=tool_status, server=server_status, access=access), self.assertRaises(AppError) as caught:
                    await self.real_state(self.db, actor(True, permissions=permissions, resource_access=access), 11)
                self.assertEqual(caught.exception.code, "mcp_tool_denied")


class EntryTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.platform_settings = settings(service_name="platform-gateway", internal_targets={"mcp-gateway": dict(
            url="https://internal-mcp.test", secret="s" * 32, scopes=["mcp:gateway"])})
        self.app = create_service_app("platform-gateway", description="isolated MCP entry", settings=self.platform_settings)
        self.app.include_router(entry.router)
        self.app.state.internal_client = SimpleNamespace(get_browser_principal=AsyncMock(return_value=actor()))
        self.forwarded = []
        def handler(request):
            self.forwarded.append(request)
            return httpx.Response(200, json=dict(items=[]))
        upstream = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        self.app.state.internal_client.client = upstream
        self.addAsyncCleanup(upstream.aclose)
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://platform.test",
            cookies={"blm_session": "c" * 43})
        self.addAsyncCleanup(self.http.aclose)

    async def test_public_entry_keeps_query_and_replaces_untrusted_identity_headers(self):
        response = await self.http.get("/api/v1/mcp/calls?page=2", headers={"Authorization": "Bearer browser-input",
            "X-User-Id": "999", "Cookie": "blm_session=" + "c" * 43 + "; extra=private"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        request = self.forwarded[0]
        self.assertEqual(str(request.url), "https://internal-mcp.test/internal/v1/mcp/calls?page=2")
        self.assertNotEqual(request.headers["Authorization"], "Bearer browser-input")
        self.assertNotIn("x-user-id", request.headers)
        self.assertNotIn("extra=", request.headers["Cookie"])

    async def test_missing_session_does_not_forward(self):
        self.http.cookies.clear()
        self.assertEqual((await self.http.get("/api/v1/mcp/tools")).status_code, 401)
        self.assertEqual(self.forwarded, [])

    async def test_binding_summary_preserves_repeated_user_ids(self):
        response = await self.http.get('/api/v1/mcp/business/bindings?user_ids=201&user_ids=202')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.forwarded[0].url.params.get_list('user_ids'), ['201', '202'])

    async def test_csrf_and_arbitrary_paths_do_not_forward(self):
        for headers in [{}, {"X-Requested-With": "XMLHttpRequest", "Origin": "https://evil.test"}]:
            response = await self.http.post("/api/v1/mcp/servers", json={}, headers=headers)
            self.assertEqual(response.status_code, 403)
        for path in ["other", "tools/1/purge", "servers/0/delete", "servers/1/enable/extra"]:
            response = await self.http.post("/api/v1/mcp/" + path, json={}, headers={"X-Requested-With": "XMLHttpRequest"})
            self.assertEqual(response.status_code, 404)
        self.assertEqual(self.forwarded, [])

    async def test_edit_routes_forward_only_supported_server_paths(self):
        for path in ("servers/10/edit", "builtin/servers/ams/edit", "builtin/servers/unknown/edit"):
            response = await self.http.post("/api/v1/mcp/" + path, json=dict(name="fixture", owner="owner", version=0),
                headers={"X-Requested-With": "XMLHttpRequest"})
            self.assertEqual(response.status_code, 404 if "unknown" in path else 200)
        self.assertEqual(len(self.forwarded), 2)

    async def test_delete_preview_and_confirm_are_forwarded_to_mcp(self):
        preview = await self.http.get("/api/v1/mcp/servers/10/delete-preview")
        self.assertEqual(preview.status_code, 200)
        payload = dict(version=0, tools_digest="a" * 64)
        response = await self.http.post("/api/v1/mcp/servers/10/delete", json=payload,
            headers={"X-Requested-With": "XMLHttpRequest"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([req.url.path for req in self.forwarded], ["/internal/v1/mcp/servers/10/delete-preview",
            "/internal/v1/mcp/servers/10/delete"])
        self.assertEqual(json.loads(self.forwarded[-1].content), payload)

    async def test_write_forwards_exact_json_once_and_rejects_oversize(self):
        body = dict(request_key=str(uuid4()), arguments=dict(query="fixture"))
        response = await self.http.post("/api/v1/mcp/tools/11/call", json=body, headers={"X-Requested-With": "XMLHttpRequest"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(self.forwarded[0].content), body)
        response = await self.http.post("/api/v1/mcp/tools/11/call", content=b"x" * 32769,
            headers={"X-Requested-With": "XMLHttpRequest"})
        self.assertEqual(response.status_code, 413)
        self.assertEqual(len(self.forwarded), 1)

    async def test_internal_service_scope_and_caller_are_required(self):
        mcp_settings = settings(trusted_callers={name: dict(secret="s" * 32, scopes=["mcp:gateway"])
            for name in ["platform-gateway", "auth-service"]})
        app = create_service_app("mcp-gateway", description="isolated MCP internal", settings=mcp_settings)
        app.include_router(routes.router)
        internal = SimpleNamespace(get_mcp_principal=AsyncMock(return_value=actor(True, permissions=["mcp:read"])))
        app.state.internal_client = internal
        db = db_fixture()
        db.execute.return_value.mappings.return_value.all.return_value = []
        async def database():
            yield db
        app.dependency_overrides[routes.database] = database
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://mcp.test") as client:
            self.assertEqual((await client.get("/internal/v1/mcp/servers")).status_code, 401)
            for issuer, scope, expected in [("platform-gateway", [], 403), ("auth-service", ["mcp:gateway"], 403),
                                            ("platform-gateway", ["mcp:gateway"], 200)]:
                issuer_settings = settings(service_name=issuer, internal_targets={"mcp-gateway": dict(
                    url="https://mcp.test", secret="s" * 32, scopes=["mcp:gateway"])})
                token = issue_service_token(issuer_settings, "mcp-gateway", frozenset(scope))
                response = await client.get("/internal/v1/mcp/servers", headers={"Authorization": "Bearer " + token})
                self.assertEqual(response.status_code, expected)
        internal.get_mcp_principal.assert_awaited_once()

    async def test_employee_tool_directory_hides_drafts_disabled_and_ungranted_tools(self):
        rows = [dict(id=index, server_id=server_id, name="tool", snapshot=SNAPSHOT, snapshot_digest="digest",
            lock_version=0, acl=acl, review_note="admin evidence", status=status, server_status=server_status,
            server_name="fixture") for index, (status, server_status, server_id, acl) in enumerate([
                (1, 1, 10, {}), (0, 1, 10, {}), (1, 0, 10, {}),
                (1, 1, 20, dict(users=["201"]))], 1)]
        db = db_fixture()
        db.execute.return_value.mappings.return_value.all.return_value = rows
        with patch.object(routes, "api_tools", return_value=[]):
            result = await routes.tools(actor(permissions=["tool:tool:call", "credential:use"],
                resource_access=server_access("use_credential")), db, request_fixture())
        self.assertEqual([row["id"] for row in result["items"]], ["1"])
        self.assertIsNone(result["items"][0]["acl"])
        self.assertEqual(result["items"][0]["review_note"], "")
        with patch.object(routes, "api_tools", return_value=[]):
            result = await routes.tools(actor(True, permissions=["mcp:read"],
                resource_access=server_access("view") + server_access("view", server_id="20")),
                db, request_fixture())
        self.assertEqual(len(result["items"]), 4)
        self.assertFalse(result["items"][-1]["available"])

    async def test_discovery_creates_draft_once_without_auto_publishing(self):
        db, request, source = db_fixture(), request_fixture(), dict(SOURCE)
        editor = actor(True, permissions=["mcp:edit"], resource_access=server_access("edit"))
        @asynccontextmanager
        async def connection(*args):
            yield {}
        with patch.object(routes, "load", new=AsyncMock(return_value=source)), patch.object(routes, "connection", new=connection), \
                patch.object(routes, "discover", new=AsyncMock(return_value=[SNAPSHOT])):
            result = await routes.discovery(10, routes.VersionInput(version=0), editor, db, request)
            self.assertEqual(result, dict(discovered=1, added=1))
            inserts = [item.args[0] for item in db.execute.call_args_list
                if item.args[0].is_insert and item.args[0].table.name == routes.tool.name]
            self.assertEqual(len(inserts), 1)
            self.assertEqual(str(inserts[0].table.c.status.server_default.arg), "0")
            db.execute.return_value.scalars.return_value.all.return_value = [transport.digest(source, SNAPSHOT)]
            result = await routes.discovery(10, routes.VersionInput(version=0), editor, db, request)
            self.assertEqual(result, dict(discovered=1, added=0))

    async def test_schema_revision_guard_refuses_old_database(self):
        db = db_fixture()
        db.scalar.return_value = "20261223_0016"
        dependency = routes.database(db)
        with self.assertRaises(AppError) as caught:
            await anext(dependency)
        self.assertEqual(caught.exception.code, "mcp_migration_required")
        db.execute.assert_not_awaited()

    async def test_schema_revision_guard_accepts_delivery_with_or_without_chat_feedback(self):
        for revision in ("20261228_0032", "20261229_0033"):
            db = db_fixture()
            db.scalar.return_value = revision
            dependency = routes.database(db)
            self.assertIs(await anext(dependency), db)
            await dependency.aclose()

    async def test_employee_call_history_is_own_only_and_management_audit_denied(self):
        db = db_fixture()
        db.execute.return_value.mappings.return_value.all.return_value = []
        await routes.calls(actor(), db, 2)
        statement = db.execute.call_args.args[0]
        self.assertIn("od_mcp_call.user_id", str(statement))
        self.assertIn([201], statement.compile().params.values())
        self.assertEqual(statement._offset_clause.value, 20)
        with self.assertRaises(AppError):
            await routes.audits(actor(), db)

    async def test_state_lookup_missing_never_executes_tool(self):
        db = db_fixture()
        with self.assertRaises(AppError) as caught:
            await routes.call_state(11, uuid4(), actor(), db)
        self.assertEqual(caught.exception.code, "mcp_call_missing")
        db.commit.assert_not_awaited()
