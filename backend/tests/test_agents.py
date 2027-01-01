"""M1: 真实隔离 MySQL、受限平台账号及实际 HTTP 路由；身份网络边界使用替身。"""

import asyncio
from datetime import datetime
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, patch

import httpx
from pydantic import ValidationError
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker

from test_model_access import AccessMySQLFixture, FixtureIdentityClient
from blm_ai_platform.auth_service.governance_models import delegation, resource, resource_access
from blm_ai_platform.auth_service.models import platform_user, local_credential, auth_user_role
from blm_ai_platform.auth_service.system_models import role_permission
from blm_ai_platform.platform_gateway import agents
from blm_ai_platform.platform_gateway.agent_models import agent, agent_audit, agent_version
from blm_ai_platform.platform_gateway.agent_runtime_models import agent_run
from blm_ai_platform.platform_gateway.agent_schemas import AgentDraft, AgentLimits
from blm_ai_platform.platform_gateway.access_models import grant_budget, model_grant, model_product, model_route
from blm_ai_platform.platform_gateway.models import model_provider, model_resource
from blm_ai_platform.platform_gateway.skill_models import skill, skill_version
from blm_ai_platform.mcp_gateway.business_api import api_tools
from blm_ai_platform.shared.app_factory import create_service_app
from blm_ai_platform.shared.browser_auth import BrowserPrincipal
from blm_ai_platform.shared.db.connection import create_mysql_engine
from blm_ai_platform.shared.db.schema import schema_revision_supported
from blm_ai_platform.shared.settings import ServiceSettings


class AgentImpactTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.actor = SimpleNamespace(admin=True, permissions=["*"], resource_access=[], environment=1)
        self.request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
            settings=SimpleNamespace(agent_runtime_enabled=True))))
        self.model = dict(product_id="1", route_id="10", route_version=1)
        self.child = dict(model=self.model, tools=[dict(name="lookup", contract_hash="a" * 64)],
                          skills=[dict(id="3", version=1, version_id="30")])
        self.node = dict(agent_id="2", version_id="20", version=1, name="成员", hash=agents.canonical_hash(self.child))
        self.parent = dict(model=self.model, coordination=dict(nodes=[self.node]))

    async def check_impacts(self, page=1, search="", changed=True):
        rows = [SimpleNamespace(id=i, name=name, published_version_id=i*10, version_no=1,
                                artifact=data, artifact_hash=agents.canonical_hash(data))
                for i, name, data in [(4, "主管", self.parent), (2, "成员", self.child)]]
        models = [SimpleNamespace(id=1, name="模型", published_route_id=10, version=1)]
        skills = [SimpleNamespace(id=3, name="退件", published_version_id=31, version=2)]
        db = SimpleNamespace(execute=AsyncMock(side_effect=[rows, models, skills]))
        tool = SimpleNamespace(name="lookup", model_dump=lambda **kwargs: dict(name="lookup", version=2))
        with patch("blm_ai_platform.platform_gateway.agent_impacts.active_api_tools", AsyncMock(return_value=[tool])):
            return await agents.impacts(self.actor, db, self.request, page, search, changed)

    async def test_direct_and_indirect_changes(self):
        result = await self.check_impacts()
        self.assertEqual(result["total"], 4)
        self.assertEqual([row["via"] for row in result["items"]], ["成员", "成员", "", ""])
        self.assertEqual({row["reason"] for row in result["items"]}, {"技能版本变化", "工具契约变化"})
        self.assertEqual((await self.check_impacts(search="主管"))["total"], 2)

    async def test_changed_member_does_not_expand_new_dependencies(self):
        self.node.update(version_id="19", version=0)
        result = await self.check_impacts(search="主管")
        self.assertEqual([r["reason"] for r in result["items"]], ["成员版本变化"])

    async def test_canvas_route_changes_and_pagination(self):
        self.parent["coordination"]["models"] = {str(i): dict(product_id=str(i), route_id="12") for i in range(2, 13)}
        first = await self.check_impacts(search="主管")
        last = await self.check_impacts(2, "主管")
        self.assertEqual((first["total"], len(first["items"]), len(last["items"])), (13, 10, 3))
        self.assertEqual(last["items"][0]["dependency"], "模型 12")
        # 11 个画布模型、主管主模型、成员引用、成员直接与间接各 3 项。
        self.assertEqual((await self.check_impacts(changed=False))["total"], 11 + 1 + 1 + 3 + 3)

    async def test_changed_route_reaches_both_member_and_supervisor(self):
        self.child["model"] = dict(self.model, route_id="9", route_version=0)
        self.node["hash"] = agents.canonical_hash(self.child)
        result = await self.check_impacts(search="模型")
        self.assertEqual([(row["name"], row["via"], row["reason"]) for row in result["items"]],
                         [("主管", "成员", "发布路由变化"), ("成员", "", "发布路由变化")])

    async def test_hidden_dependencies_are_not_searchable(self):
        self.actor.admin = False
        self.actor.permissions = ["agent:read", "agent:edit"]
        self.assertEqual((await self.check_impacts(search="lookup", changed=False))["total"], 0)
        self.assertEqual((await self.check_impacts(search="退件", changed=False))["total"], 0)
        self.assertTrue(any(item["reason"] == "本人无执行权" for item in (await self.check_impacts())["items"]))

    async def test_missing_edit_permission_denied(self):
        self.actor.permissions = ["agent:read"]
        with self.assertRaises(agents.AppError) as exc:
            await self.check_impacts()
        self.assertEqual(exc.exception.status_code, 403)


class AgentInputTests(TestCase):
    def test_graph_rejects_cycles_orphans_unlinked_references_and_invalid_branches(self):
        from blm_ai_platform.platform_gateway.agent_schemas import Workflow
        a = dict(id="n1", kind="model", target="1", title="A", x=20, y=30)
        b = dict(a, id="n2")
        edge = dict(source="n1", target="n2")
        for nodes, links in [([a, b], []), ([a,b], [edge, dict(source="n2",target="n1")]),
                ([a,dict(b, mapping="{{n3}}")], [edge]), ([a,b], [dict(edge,branch="yes")]),
                ([dict(a, kind="condition", match="test"), b], [dict(edge,branch="yes")]),
                ([a, b], [edge,edge]), ([a,dict(b,kind="tool",mapping="[]")],[edge])]:
            with self.subTest(nodes=nodes, links=links), self.assertRaises(ValidationError):
                Workflow(nodes=nodes, edges=links)

    def test_graph_mapping_preserves_native_values_and_does_not_expand_input(self):
        from blm_ai_platform.platform_gateway.agent_workflow import render
        from blm_ai_platform.shared.errors import AppError
        ctx = dict(input="{{n1.name}}", n1='{"rows":[{"id":123}]}')
        self.assertEqual(render(dict(id="{{n1.rows.0.id}}", text="任务 {{input}}"),ctx),
            dict(id=123, text="任务 {{n1.name}}"))
        with self.assertRaises(AppError):
            render("{{n1.missing}}", ctx)

    def test_coordination_cannot_nest_duplicate_or_start_with_condition(self):
        node = dict(agent_id="1", goal="查询")
        for config in [dict(mode="team", nodes=[node], delegatable=True),
                dict(mode="team", nodes=[node, node]), dict(mode="flow", nodes=[]),
                dict(mode="flow", nodes=[dict(node, when_contains="缺货")]),
                dict(mode="single", delegatable=True),
                dict(mode="flow", nodes=[dict(node, agent_id=str(i)) for i in range(1, 7)])]:
            with self.subTest(config=config), self.assertRaises(ValidationError):
                AgentDraft(coordination=config)

    def test_planner_rejects_empty_duplicate_or_injected_fields(self):
        from blm_ai_platform.platform_gateway.agent_coordination import planned_steps
        from blm_ai_platform.shared.errors import AppError
        for plan in ['[]', 'not json', '[{"agent_id":"1","goal":"查询","tools":["external"]}]',
                '[{"agent_id":"1","goal":"A"},{"agent_id":"1","goal":"B"}]']:
            with self.subTest(plan=plan), self.assertRaises(AppError):
                planned_steps(plan, [dict(agent_id="1"), dict(agent_id="2")])

    def test_flow_uses_last_executed_answer_and_reserves_summary(self):
        from blm_ai_platform.platform_gateway.agent_coordination import initial_state, advance, stage_input
        nodes = [dict(agent_id=str(i), name=f"成员{i}", when_contains=word, goal="测试")
            for i, word in enumerate(["", "异常", "正常"], 1)]
        config = dict(mode="flow", review=False, nodes=nodes)
        state = initial_state(config)
        self.assertTrue(advance(state, config, "正常"))
        self.assertEqual(state["skipped"], ["成员2"])
        members = {"3": dict(artifact=dict(name="成员3", tools=[dict(name="lookup")], limits=dict(max_model_calls=3)))}
        _, tools, label, _, _ = stage_input(dict(coordination=config), members, state, "合成问题", 2)
        self.assertEqual(label, "成员3")
        self.assertEqual(tools, [])
        self.assertTrue(advance(state, config, "完成"))
        self.assertEqual(state["stage"], "summary")
        self.assertFalse(advance(state, config, "最终结果"))

    def test_limits_and_identifiers_fail_closed(self):
        for changes in [dict(max_model_calls=9), dict(parallel_reads=3), dict(parallel_writes=2),
            dict(max_cost="0"), dict(max_tokens=True), dict(run_timeout_seconds=2, node_timeout_seconds=3)]:
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                AgentLimits.model_validate(changes)
        for changes in [dict(model_product_id=str(2**63)), dict(tools=["a", "a"]),
            dict(template="write-v1"), dict(skill_version_ids=["1", "1"])]:
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                AgentDraft.model_validate(changes)

    def test_hash_is_canonical_and_nonfinite_values_are_rejected(self):
        self.assertEqual(agents.canonical_hash(dict(b=2, a="中")), agents.canonical_hash(dict(a="中", b=2)))
        with self.assertRaises(ValueError):
            agents.canonical_hash(dict(a=float("nan")))

    def test_0028_compatibility_requires_disabled_feature(self):
        self.assertTrue(schema_revision_supported("20261225_0028", agent_definitions_enabled=False))
        self.assertFalse(schema_revision_supported("20261225_0028", agent_definitions_enabled=True))
        self.assertFalse(schema_revision_supported("unknown", agent_definitions_enabled=False))


class AgentMySQLFixture(AccessMySQLFixture):
    @classmethod
    async def create_runtime_user(cls):
        await super().create_runtime_user()
        engine = create_mysql_engine(cls.root_settings.model_copy(update={"database": cls.database}))
        try:
            async with engine.begin() as db:
                for table, rights in [(agent, "SELECT, INSERT, UPDATE"), (agent_version, "SELECT, INSERT"),
                    (agent_audit, "SELECT, INSERT"), (agent_run, "SELECT")]:
                    await db.execute(sa.text(f"GRANT {rights} ON `{cls.database}`.`{table.name}` TO '{cls.runtime_user}'@'localhost'"))
        finally:
            await engine.dispose()

    async def asyncSetUp(self):
        self.root_engine = create_mysql_engine(self.root_settings.model_copy(update={"database": self.database}))
        self.addAsyncCleanup(self.root_engine.dispose)
        async with self.root_engine.begin() as db:
            for table in [agent_audit, agent_version, agent, resource_access, resource, delegation,
                auth_user_role, local_credential, platform_user, role_permission, grant_budget, model_grant, model_route, model_product,
                model_resource, model_provider, skill_version, skill]:
                await db.execute(table.delete())
            await db.execute(sa.text("UPDATE alembic_version SET version_num='20261228_0032'"))
            await db.execute(model_provider.insert().values(id=11, code="deepseek", name="合成厂商", base_url="https://api.deepseek.com", status=1))
            await db.execute(model_resource.insert().values(id=111, provider_id=11, model_code="fixture", name="合成模型", status=1))
            await db.execute(model_product.insert().values(id=1, code="fixture", name="合成模型", status=1, published_route_id=2))
            await db.execute(model_route.insert().values(id=2, product_id=1, version=1, resource_id=111,
                provider_id=11, provider_code="deepseek", model_code="fixture", base_url="https://api.deepseek.com", system_prompt="原始指令"))
            await db.execute(sa.text("INSERT INTO sys_role (id,code,name,status) VALUES (61,'agent-fixture','合成测试角色',1) ON DUPLICATE KEY UPDATE status=1"))
            await db.execute(role_permission.insert().values(id=6101, role_id=61, permission="agent:*"))
            for uid in (201, 202):
                await db.execute(platform_user.insert().values(id=uid, username=f"agent_{uid}", display_name="合成人员", status=1))
                await db.execute(local_credential.insert().values(id=uid, user_id=uid, status=1))
                await db.execute(auth_user_role.insert().values(id=uid, user_id=uid, role_id=61, valid_until=datetime(2999, 1, 1)))
        self.engine = create_mysql_engine(self.root_settings.model_copy(update={
            "database": self.database, "username": self.runtime_user, "password": self.runtime_password}))
        self.addAsyncCleanup(self.engine.dispose)
        self.app = create_service_app("platform-gateway", description="M1 isolated validation", settings=ServiceSettings(
            service_name="platform-gateway", environment="test", storage_required=False, log_level="ERROR", agent_definitions_enabled=True))
        self.app.include_router(agents.router)
        self.app.state.storage = SimpleNamespace(session_factory=async_sessionmaker(self.engine, expire_on_commit=False))
        self.identity = FixtureIdentityClient()
        self.cookies = {201: "a" * 43, 202: "b" * 43}
        for uid, token in self.cookies.items():
            person = BrowserPrincipal(id=str(uid), username=f"agent_{uid}", display_name="合成人员", admin=False,
                permissions=["agent:*"], resource_access=[dict(resource_type="model", resource_id="1", action="invoke", environment=1)])
            self.identity.people[uid] = person
            self.identity.tokens[token] = person
        self.app.state.internal_client = self.identity
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)

    async def created(self):
        item = self.accept(await self.request("POST", "/agents", 201, dict(code="fixture-agent", name="合成Agent")), 201)
        return item["id"]

    def allow(self, ident, uid=201, environment=1):
        self.identity.people[uid].resource_access.extend(dict(resource_type="agent", resource_id=ident,
            action=action, environment=environment) for action in ("view", "edit"))

    def draft_body(self, lock=0, **changes):
        draft = AgentDraft(instructions="仅合成数据", model_product_id="1", limits=AgentLimits(max_tokens=100,
            max_cost="1", run_timeout_seconds=60, node_timeout_seconds=10, approval_ttl_seconds=60)).model_dump()
        draft.update(changes)
        return dict(lock_version=lock, name="合成Agent", description="合成数据用途", draft=draft)

    async def prepared(self):
        ident = await self.created()
        self.allow(ident)
        self.accept(await self.request("PUT", f"/agents/{ident}/draft", 201, self.draft_body()))
        return ident


class AgentMySQLTests(AgentMySQLFixture):
    async def test_graph_debug_routes_samples_without_dispatch(self):
        a = dict(id="n1", kind="condition", match="缺货", title="条件", x=20, y=30)
        b = dict(id="n2", kind="model", target="1", title="模型", x=120, y=30)
        c = dict(id="n3", kind="merge", title="结果", x=300, y=30)
        graph = dict(nodes=[a,b,c],edges=[dict(source="n1",target="n2",branch="yes"),
            dict(source="n1",target="n3",branch="no"),dict(source="n2",target="n3")])
        for text, hit in [("缺货",True),("正常",False)]:
            body=dict(workflow=graph, question=text, samples=dict(n2="查询记录"))
            trace=self.accept(await self.request("POST", "/agents/workflow-debug", 201, body))["trace"]
            self.assertEqual(trace[1]["active"],hit)
            self.assertEqual(trace[2]["output"], {"n2":"查询记录"} if hit else {"n1":"正常"})
        self.identity.people[202].permissions=["agent:read"]
        self.accept(await self.request("POST", "/agents/workflow-debug", 202, body),403)

    async def test_preview_checks_configuration_without_saving_or_running(self):
        ident = await self.prepared()
        data = self.draft_body()
        del data["lock_version"]
        body = dict(id=ident, **data)
        result = self.accept(await self.request("POST", "/agents/preview", 201, body))
        self.assertIn("模型推理", result["steps"])
        body["draft"]["coordination"] = dict(mode="flow", nodes=[dict(agent_id=ident, goal="分析")])
        self.accept(await self.request("POST", "/agents/preview", 201, body), 422)
        self.assertEqual(self.accept(await self.request("GET", f"/agents/{ident}/versions", 201))["total"], 0)
        self.assertEqual(self.accept(await self.request("GET", f"/agents/{ident}", 201))["lock_version"], 1)

    async def test_agent_delete_requires_current_edit_scope_and_preserves_history(self):
        ident = await self.prepared()
        self.accept(await self.request("POST", f"/agents/{ident}/versions", 201, dict(draft_lock_version=1)), 201)
        self.identity.people[202].permissions = ["agent:read"]
        path = f"/agents/{ident}/delete"
        current = dict(lock_version=2)
        self.accept(await self.request("POST", path, 202, current), 403)
        self.accept(await self.request("POST", path, 201, dict(lock_version=1)), 409)
        await self.modify(agent_run.insert().values(id=int(ident), agent_id=int(ident), status=1))
        self.accept(await self.request("POST", path, 201, current), 409)
        await self.modify(agent_run.update().where(agent_run.c.id == int(ident)).values(status=3))
        await self.modify(agent.update().where(agent.c.id == int(ident)).values(status=1))
        self.accept(await self.request("POST", path, 201, current), 409)
        await self.modify(agent.update().where(agent.c.id == int(ident)).values(status=2))
        self.assertEqual(self.accept(await self.request("POST", path, 201, current))["status"], "deleted")
        self.accept(await self.request("GET", f"/agents/{ident}", 201), 404)
        async with self.root_engine.connect() as db:
            self.assertEqual(await db.scalar(sa.select(agent.c.is_deleted).where(agent.c.id == int(ident))), 1)
            self.assertEqual(await db.scalar(sa.select(sa.func.count()).select_from(agent_version)
                .where(agent_version.c.agent_id == int(ident), agent_version.c.is_deleted == 0)), 1)
            self.assertEqual(await db.scalar(sa.select(agent_run.c.status).where(agent_run.c.id == int(ident))), 3)
            self.assertEqual(await db.scalar(sa.select(sa.func.count()).select_from(agent_audit)
                .where(agent_audit.c.agent_id == int(ident), agent_audit.c.action == "agent:delete")), 1)

    async def test_migration_menu_is_disabled_without_automatic_role_grants(self):
        async with self.root_engine.connect() as db:
            self.assertEqual(await db.scalar(sa.text("SELECT status FROM sys_menu WHERE id=107")), 0)
            self.assertEqual(await db.scalar(sa.text("SELECT COUNT(*) FROM sys_role_menu WHERE menu_id=107")), 0)

    async def test_feature_and_schema_guards(self):
        self.app.state.settings.agent_definitions_enabled = False
        self.accept(await self.request("GET", "/agents", 201), 404)
        self.app.state.settings.agent_definitions_enabled = True
        await self.modify(sa.text("UPDATE alembic_version SET version_num='20261225_0028'"))
        self.accept(await self.request("GET", "/agents", 201), 503)

    async def test_reader_needs_current_environment_object_scope(self):
        ident = await self.created()
        self.identity.people[201].permissions = ["agent:read"]
        self.accept(await self.request("GET", f"/agents/{ident}", 201), 403)
        self.allow(ident, environment=3)
        self.accept(await self.request("GET", f"/agents/{ident}", 201), 403)
        self.assertEqual(self.accept(await self.request("GET", "/agents", 201))["total"], 0)
        self.allow(ident)
        self.accept(await self.request("GET", f"/agents/{ident}", 201))
        self.identity.people[201].permissions = []
        self.accept(await self.request("GET", f"/agents/{ident}", 201), 403)

    async def test_recovery_lists_only_creator_metadata_without_individual_registration(self):
        ident = await self.created()
        result = self.accept(await self.request("GET", "/agents/registration-options", 201))
        self.assertEqual(set(result["items"][0]), {"id", "code", "name"})
        self.assertEqual(self.accept(await self.request("GET", "/agents/registration-options", 202))["total"], 0)
        async with self.root_engine.connect() as db:
            self.assertEqual(await db.scalar(sa.select(sa.func.count()).select_from(resource_access)), 0)

    async def test_admin_can_view_without_individual_grants(self):
        ident = await self.created()
        self.identity.people[201].admin = True
        self.identity.people[201].permissions = ["agent:read"]
        self.accept(await self.request("GET", f"/agents/{ident}", 201))
        async with self.root_engine.connect() as db:
            self.assertEqual(await db.scalar(sa.select(sa.func.count()).select_from(resource_access)), 0)

    async def test_concurrent_edit_and_candidate_each_have_one_winner(self):
        ident = await self.created()
        self.allow(ident)
        results = await asyncio.gather(*(self.request("PUT", f"/agents/{ident}/draft", 201, self.draft_body()) for _ in range(2)))
        self.assertEqual(sorted(r.status_code for r in results), [200, 409])
        results = await asyncio.gather(*(self.request("POST", f"/agents/{ident}/versions", 201, dict(draft_lock_version=1)) for _ in range(2)))
        self.assertEqual(sorted(r.status_code for r in results), [201, 409])
        self.assertEqual(self.accept(await self.request("GET", f"/agents/{ident}/versions", 201))["total"], 1)

    async def test_candidate_snapshot_does_not_change_with_draft_or_route(self):
        ident = await self.prepared()
        version = self.accept(await self.request("POST", f"/agents/{ident}/versions", 201, dict(draft_lock_version=1)), 201)
        first = self.accept(await self.request("GET", f"/agents/{ident}/versions/{version['id']}", 201))
        self.assertEqual(first["artifact_hash"], agents.canonical_hash(first["artifact"]))
        self.assertFalse(first["artifact"]["graph"]["writes_enabled"])
        self.accept(await self.request("PUT", f"/agents/{ident}/draft", 201, self.draft_body(2, instructions="改动")))
        await self.modify(model_route.update().values(system_prompt="变化"))
        self.assertEqual(self.accept(await self.request("GET", f"/agents/{ident}/versions/{version['id']}", 201)), first)
        logs = self.accept(await self.request("GET", f"/agents/{ident}/audits", 201))
        self.assertEqual(logs["total"], 4)
        self.assertNotIn("仅合成数据", str(logs))

    async def test_incomplete_candidate_and_unavailable_references_fail_without_version(self):
        ident = await self.created()
        self.allow(ident)
        self.accept(await self.request("POST", f"/agents/{ident}/versions", 201, dict(draft_lock_version=0)), 422)
        self.accept(await self.request("PUT", f"/agents/{ident}/draft", 201, self.draft_body(tools=["missing"])))
        self.accept(await self.request("POST", f"/agents/{ident}/versions", 201, dict(draft_lock_version=1)), 403)
        self.identity.people[201].permissions.append("tool:missing:call")
        self.accept(await self.request("POST", f"/agents/{ident}/versions", 201, dict(draft_lock_version=1)), 409)
        self.assertEqual(self.accept(await self.request("GET", f"/agents/{ident}/versions", 201))["total"], 0)

    async def test_candidate_and_audit_runtime_update_delete_privileges_are_denied(self):
        ident = await self.prepared()
        self.accept(await self.request("POST", f"/agents/{ident}/versions", 201, dict(draft_lock_version=1)), 201)
        for table in (agent_version, agent_audit):
            for statement in (table.update().values(lock_version=99), table.delete()):
                async with self.engine.begin() as db:
                    with self.assertRaises(sa.exc.DBAPIError) as caught:
                        await db.execute(statement)
                    self.assertEqual(caught.exception.orig.args[0], 1142)

    async def test_skill_and_tool_contracts_are_frozen_and_stale_skill_is_rejected(self):
        tool = api_tools(self.app.state.settings)[0]
        self.identity.people[201].permissions.extend(["skill:read", "tool:" + tool.name + ":call"])
        self.identity.people[201].resource_access.append(dict(resource_type="skill", resource_id="42", action="use", environment=1))
        await self.modify(skill.insert().values(id=42, code="agent-skill", name="合成Skill", status=1, published_version_id=43))
        await self.modify(skill_version.insert().values(id=43, skill_id=42, version=1, snapshot=dict(instructions="原技能指令")))
        ident = await self.created()
        self.allow(ident)
        self.accept(await self.request("PUT", f"/agents/{ident}/draft", 201,
            self.draft_body(skill_version_ids=["43"], tools=[tool.name])))
        version = self.accept(await self.request("POST", f"/agents/{ident}/versions", 201, dict(draft_lock_version=1)), 201)
        snapshot = self.accept(await self.request("GET", f"/agents/{ident}/versions/{version['id']}", 201))["artifact"]
        self.assertEqual(snapshot["skills"], [dict(instructions="原技能指令")])
        self.assertEqual(snapshot["tools"][0]["contract_hash"], agents.canonical_hash(tool.model_dump(mode="json")))
        await self.modify(skill.update().values(status=2))
        self.accept(await self.request("POST", f"/agents/{ident}/versions", 201, dict(draft_lock_version=2)), 409)
        self.assertEqual(self.accept(await self.request("GET", f"/agents/{ident}/versions/{version['id']}", 201))["artifact"], snapshot)

    async def test_candidate_requires_model_object_permission(self):
        ident = await self.prepared()
        self.identity.people[201].resource_access = [item for item in self.identity.people[201].resource_access if item["resource_type"] != "model"]
        self.accept(await self.request("POST", f"/agents/{ident}/versions", 201, dict(draft_lock_version=1)), 403)
        self.assertEqual(self.accept(await self.request("GET", f"/agents/{ident}/versions", 201))["total"], 0)

    async def test_read_only_detail_respects_linked_model_access(self):
        ident = await self.prepared()
        actor = self.identity.people[201]
        actor.permissions = ["agent:read"]
        path = f"/agents/{ident}?references=true"
        self.accept(await self.request("GET", "/agents/options", 201), 403)
        refs = self.accept(await self.request("GET", path, 201))["references"]
        self.assertEqual([model["id"] for model in refs["models"]], ["1"])
        self.assertTrue(refs["models"][0]["name"])
        self.assertEqual(refs["tools"], [])
        actor.resource_access = [v for v in actor.resource_access if v["resource_type"] != "model"]
        self.assertEqual(self.accept(await self.request("GET", path, 201))["references"]["models"], [])

    async def test_role_model_access_is_required_even_with_historical_subscription(self):
        ident = await self.prepared()
        self.identity.people[201].resource_access = [v for v in self.identity.people[201].resource_access if v["resource_type"] != "model"]
        await self.modify(model_grant.insert().values(id=81, application_id=81, user_id=201, product_id=1,
            route_id=2, status=1, valid_until=datetime(2999, 1, 1)))
        await self.modify(grant_budget.insert().values(id=82, grant_id=81, currency=1, monthly_limit=1))
        self.assertEqual(self.accept(await self.request("GET", "/agents/options", 201))["models"], [])
        self.accept(await self.request("POST", f"/agents/{ident}/versions", 201, dict(draft_lock_version=1)), 403)
        self.identity.people[201].resource_access.append(dict(resource_type="model", resource_id="1", action="invoke", environment=1))
        self.assertEqual([v["id"] for v in self.accept(await self.request("GET", "/agents/options", 201))["models"]], ["1"])
        result = self.accept(await self.request("POST", f"/agents/{ident}/versions", 201, dict(draft_lock_version=1)), 201)
        saved = self.accept(await self.request("GET", f"/agents/{ident}/versions/{result['id']}", 201))
        self.assertEqual(saved["artifact"]["model"]["route_id"], "2")
        self.assertEqual(self.accept(await self.request("GET", "/agents/options", 202))["models"][0]["id"], "1")
        self.identity.people[202].resource_access = []
        self.assertEqual(self.accept(await self.request("GET", "/agents/options", 202))["models"], [])

    async def test_inactive_foreign_or_stale_subscription_cannot_generate_candidate(self):
        ident = await self.prepared()
        self.identity.people[201].resource_access = [v for v in self.identity.people[201].resource_access if v["resource_type"] != "model"]
        await self.modify(model_grant.insert().values(id=81, application_id=81, user_id=201, product_id=1,
            route_id=2, status=1, valid_until=datetime(2999, 1, 1)))
        await self.modify(grant_budget.insert().values(id=82, grant_id=81, currency=1, monthly_limit=1))
        for changes in [dict(user_id=202), dict(tenant_id=1), dict(status=2), dict(is_deleted=1),
            dict(valid_from=datetime(2998, 1, 1)), dict(valid_until=datetime(2000, 1, 1)), dict(route_id=99)]:
            with self.subTest(changes=changes):
                await self.modify(model_grant.update().values(user_id=201, tenant_id=0, status=1, is_deleted=0,
                    valid_from=datetime(1970, 1, 1), valid_until=datetime(2999, 1, 1), route_id=2))
                await self.modify(model_grant.update().values(**changes))
                self.assertEqual(self.accept(await self.request("GET", "/agents/options", 201))["models"], [])
                self.accept(await self.request("POST", f"/agents/{ident}/versions", 201, dict(draft_lock_version=1)), 403)
        await self.modify(model_grant.update().values(route_id=2))
        await self.modify(grant_budget.update().values(is_deleted=1))
        self.assertEqual(self.accept(await self.request("GET", "/agents/options", 201))["models"], [])
        self.accept(await self.request("POST", f"/agents/{ident}/versions", 201, dict(draft_lock_version=1)), 403)
        self.assertEqual(self.accept(await self.request("GET", f"/agents/{ident}/versions", 201))["total"], 0)
