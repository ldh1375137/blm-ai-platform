"""真实MySQL、LangGraph与模型网关；厂商HTTP和身份服务使用隔离替身"""

import asyncio
import json
import os
import sys
from types import SimpleNamespace
from pathlib import Path
from unittest import TestSuite
from unittest.mock import AsyncMock, patch
import uvicorn

import httpx
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker

from test_model_invocation import InvocationMySQLTests
from blm_ai_platform.platform_gateway import agents, agent_tasks, agent_execution, agent_actions, agent_releases
from blm_ai_platform.platform_gateway.agent_models import agent, agent_version, agent_audit
from blm_ai_platform.platform_gateway.agent_delivery_models import metadata as delivery_metadata, operation
from blm_ai_platform.platform_gateway.agent_runtime_models import agent_run, agent_event, agent_outbox
from blm_ai_platform.platform_gateway.agent_schemas import AgentDraft, AgentLimits
from blm_ai_platform.platform_gateway.invocation_models import usage_attempt
from blm_ai_platform.platform_gateway.model_client import ModelClient
from blm_ai_platform.shared.clients import InternalServiceClient
from blm_ai_platform.shared.db.connection import create_mysql_engine
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.settings import ServiceSettings
from blm_ai_platform.workers.agent_runtime import invoke
from blm_ai_platform.workers.agent_store import RunStore
from blm_ai_platform.workers.checkpoint_models import checkpoint, pending_write, step


class AgentRuntimeMySQLTests(InvocationMySQLTests):
    async def request(self, method, path, user=201, body=None, headers=None):
        self.client._transport.raise_app_exceptions = True
        if not getattr(self, "bootstrap_done", False):
            self.identity.people[101].permissions = ["model:read", "model:edit", "model:publish",
                "model:subscription:review", "budget:manage", "key:manage", "cost:read"]
            self.identity.people[201].permissions = ["model:read", "model:invoke", "key:manage"]
        return await super().request(method, path, user, body, headers)

    @classmethod
    async def create_runtime_user(cls):
        await super().create_runtime_user()
        engine = create_mysql_engine(cls.root_settings.model_copy(update={"database": cls.database}))
        try:
            async with engine.begin() as db:
                for table, rights in ((agent, "SELECT, INSERT, UPDATE"), (agent_version, "SELECT, INSERT"), (agent_audit, "SELECT, INSERT")):
                    await db.execute(sa.text(f"GRANT {rights} ON `{cls.database}`.`{table.name}` TO '{cls.runtime_user}'@'localhost'"))
                for name in ("20261225_0025_permission_grants.sql", "20261225_0026_permission_grants.sql", "20261228_0030_agent_grants.sql", "20261228_agent_sandbox_grants.sql", "20261228_0032_agent_grants.sql"):
                    for line in (Path(__file__).resolve().parents[1] / "sql" / name).read_text(encoding="utf-8").splitlines():
                        if line.startswith("GRANT ") and "'blmai_platform'@'localhost'" in line:
                            await db.execute(sa.text(line.rstrip(";").replace("`blm_ai_platform`", f"`{cls.database}`")
                                .replace("'blmai_platform'", f"'{cls.runtime_user}'")))
        finally:
            await engine.dispose()

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.bootstrap_done = True
        async with self.root_engine.begin() as db:
            for table in (*delivery_metadata.sorted_tables, pending_write, checkpoint, step, agent_outbox,
                agent_event, agent_run, agent_audit, agent_version, agent):
                await db.execute(table.delete())
        for router in (agents.router, agent_tasks.router, agent_execution.router, agent_actions.router, agent_releases.router):
            self.app.include_router(router)
        settings = self.app.state.settings
        self.app.state.settings = settings.model_copy(update={"agent_definitions_enabled": True,
            "agent_runtime_enabled": True, "agent_sandbox_enabled": True, "trusted_callers": ServiceSettings(service_name="platform-gateway",
                environment="test", storage_required=False, trusted_callers={"agent-worker":
                    dict(secret="s" * 48, scopes=["agent:execute"])}).trusted_callers})
        actor = self.identity.people[201]
        actor.permissions += ["agent:*", "model:invoke"]
        created = self.accept(await self.request("POST", "/agents", 201, dict(code="runtime-fixture", name="合成运行Agent")), 201)
        self.ident = created["id"]
        actor.resource_access += [dict(resource_type="agent", resource_id=self.ident, action=action, environment=1)
            for action in ("view", "run", "edit", "publish")]
        draft = AgentDraft(instructions="只读测试", model_product_id=self.product["id"], limits=AgentLimits(
            max_tokens=100000, max_cost="1", run_timeout_seconds=60, node_timeout_seconds=10, approval_ttl_seconds=60)).model_dump()
        self.accept(await self.request("PUT", f"/agents/{self.ident}/draft", 201,
            dict(lock_version=0, name="合成运行Agent", description="", draft=draft)))
        self.version = self.accept(await self.request("POST", f"/agents/{self.ident}/versions", 201,
            dict(draft_lock_version=1)), 201)["id"]
        await self.modify(agent.update().where(agent.c.id == int(self.ident)).values(status=1, published_version_id=int(self.version)))
        self.vendor_count = 0
        self.vendor_tools = False
        async def vendor(request):
            self.vendor_count += 1
            if self.vendor_timeout:
                raise httpx.ReadTimeout("合成超时", request=request)
            values = [dict(choices=[dict(index=0, delta=dict(content="合成回答"), finish_reason="stop")]),
                dict(choices=[], usage=dict(prompt_tokens=100, completion_tokens=10, total_tokens=110))]
            if self.vendor_tools and self.vendor_count == 1:
                values[0] = dict(choices=[dict(index=0, delta=dict(tool_calls=[dict(index=0, id="call_fixture",
                    type="function", function=dict(name=self.tool.name, arguments="{}"))]), finish_reason="tool_calls")])
            text = ''.join('data: ' + json.dumps(value) + '\n\n' for value in values) + 'data: [DONE]\n\n'
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=text)
        upstream = httpx.AsyncClient(transport=httpx.MockTransport(vendor))
        self.addAsyncCleanup(upstream.aclose)
        self.app.state.model_client = ModelClient(upstream)
        worker_settings = ServiceSettings(service_name="agent-worker", environment="test", storage_required=False,
            internal_targets={"platform-gateway": dict(url="http://test", secret="s" * 48, scopes=["agent:execute"])})
        self.worker = InternalServiceClient(worker_settings, self.client)
        self.store = RunStore(async_sessionmaker(self.root_engine, expire_on_commit=False), run_mode=1)
        self.base = f"/agents/{self.ident}/runs"

    async def task(self, key="formal-runtime"):
        return self.accept(await self.request("POST", self.base, 201, dict(request_key=key, request="合成问题")), 201)["id"]

    async def test_agent_real_graph_gateway_budget_cost_and_recovery_use_one_attempt(self):
        ident = await self.task()
        lease = await self.store.claim("worker")
        await invoke(self.store, lease, self.worker)
        # 模拟图完成后、最终状态提交前进程退出；重新进入不能重发模型
        await invoke(self.store, lease, self.worker)
        await self.store.finish(lease)
        result = self.accept(await self.request("GET", f"{self.base}/{ident}", 201))
        self.assertEqual(result["answer"], "合成回答")
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(len(result["costs"]), 1)
        self.assertEqual(result["costs"][0]["tokens"], 110)
        self.assertEqual(result["costs"][0]["status"], 2)
        self.assertEqual(self.vendor_count, 1)

    async def test_agent_chat_cards_follow_private_conversation_owner_and_current_scope(self):
        from blm_ai_platform.platform_gateway.chat_models import conversation
        self.app.include_router(agent_tasks.chat_router)
        async with self.root_engine.begin() as db:
            await db.run_sync(lambda connection: conversation.create(connection, checkfirst=True))
            await db.execute(conversation.insert().values(id=99001,owner_user_id=201,title="合成任务会话"))
        result=self.accept(await self.request("POST",self.base,201,
            dict(request_key="chat-card",request="合成问题",conversation_id="99001")),201)
        path="/chat/conversations/99001/agent-runs"
        cards=self.accept(await self.request("GET",path,201))
        self.assertEqual(cards["total"],1)
        self.assertEqual(cards["items"][0]["id"],result["id"])
        self.accept(await self.request("GET",path,202),404)
        self.identity.people[201].resource_access=[]
        self.assertEqual(self.accept(await self.request("GET",path,201))["total"],0)
        self.assertEqual(self.vendor_count,0)

    async def test_agent_process_exit_and_new_worker_restore_without_vendor_replay(self):
        ident = await self.task("formal-process-recovery")
        lease = await self.store.claim("process_first", lease_seconds=60)
        server = uvicorn.Server(uvicorn.Config(self.app, host="127.0.0.1", port=0, lifespan="off", log_level="critical"))
        service = asyncio.create_task(server.serve())
        try:
            for _ in range(100):
                if server.started:
                    break
                await asyncio.sleep(.02)
            self.assertTrue(server.started)
            port = server.servers[0].sockets[0].getsockname()[1]
            async def child(current, crash):
                config = self.root_settings.model_dump(mode="json")
                config.update(database=self.database, password=self.root_settings.password.get_secret_value())
                payload = dict(mysql=config, port=port, run_id=current.run_id, owner=current.owner,
                    fence=current.fence_token, crash=crash)
                env = {**os.environ, "BLM_FORMAL_PROCESS_FIXTURE": json.dumps(payload)}
                process = await asyncio.create_subprocess_exec(sys.executable, "-X", "utf8", "-B", "-c",
                    "import asyncio; from test_agent_runtime import process_fixture; asyncio.run(process_fixture())",
                    env=env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                try:
                    _, stderr = await asyncio.wait_for(process.communicate(), timeout=35)
                finally:
                    if process.returncode is None:
                        process.kill()
                        await process.wait()
                self.assertEqual(process.returncode, 23 if crash else 0, stderr.decode(errors="replace")[-2000:])
            await child(lease, True)
            await self.modify(agent_run.update().where(agent_run.c.id == int(ident)).values(
                lease_until=sa.text("UTC_TIMESTAMP() - INTERVAL 1 SECOND")))
            replacement = await self.store.claim("process_second", lease_seconds=60)
            self.assertGreater(replacement.fence_token, lease.fence_token)
            await child(replacement, False)
            result = self.accept(await self.request("GET", f"{self.base}/{ident}", 201))
            self.assertEqual(result["status"], "succeeded")
            self.assertEqual(self.vendor_count, 1)
            self.assertEqual(len(result["costs"]), 1)
        finally:
            server.should_exit = True
            await service

    async def test_agent_unknown_result_is_not_retried_and_reservation_is_preserved(self):
        ident = await self.task()
        lease = await self.store.claim("worker")
        self.vendor_timeout = True
        with self.assertRaises(AppError):
            await invoke(self.store, lease, self.worker)
        self.vendor_timeout = False
        with self.assertRaises(AppError) as caught:
            await invoke(self.store, lease, self.worker)
        self.assertEqual(caught.exception.code, "agent_operation_unknown")
        await self.store.finish(lease, error_code=caught.exception.code)
        result = self.accept(await self.request("GET", f"{self.base}/{ident}", 201))
        self.assertEqual(result["status"], "reconciling")
        self.assertEqual(result["costs"][0]["status"], 1)
        self.assertGreater(float(result["costs"][0]["reserved"]), 0)
        self.assertEqual(self.vendor_count, 1)
        blocked = await self.request("POST", f"{self.base}/{ident}/reconcile", 201, {})
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.json()["error"]["code"], "agent_cost_reconciliation_required")
        # 模拟既有账本核验已完成；任务关闭接口本身不能替代费用结算
        await self.modify(usage_attempt.update().where(usage_attempt.c.id == int(result["costs"][0]["attempt_id"]))
            .values(status=2))
        closed = self.accept(await self.request("POST", f"{self.base}/{ident}/reconcile", 201, {}))
        self.assertEqual(closed["status"], "failed")
        self.assertEqual(self.vendor_count, 1)

    async def test_agent_revoked_capability_prevents_vendor_dispatch(self):
        await self.task()
        lease = await self.store.claim("worker")
        self.identity.people[201].permissions = ["agent:read"]
        with self.assertRaises(AppError):
            await invoke(self.store, lease, self.worker)
        self.assertEqual(self.vendor_count, 0)

    async def test_agent_budget_blocks_before_dispatch_and_cancel_preserves_settled_cost(self):
        from blm_ai_platform.platform_gateway.agent_policy import enforce_task_budget
        ident = await self.task("budget-blocked")
        lease = await self.store.claim("budget_worker")
        def reject(limits, attempts, **values):
            return enforce_task_budget({**limits, "max_cost": "0.000001"}, attempts, **values)
        with patch("blm_ai_platform.platform_gateway.agent_policy.enforce_task_budget", side_effect=reject):
            with self.assertRaises(AppError) as caught:
                await invoke(self.store, lease, self.worker)
        self.assertEqual(caught.exception.code, "agent_task_limit")
        self.assertEqual(self.vendor_count, 0)
        await self.store.finish(lease, error_code=caught.exception.code)
        other = await self.task("cancel-after-model")
        lease = await self.store.claim("cancel_worker")
        await invoke(self.store, lease, self.worker)
        self.accept(await self.request("POST", f"{self.base}/{other}/cancel", 201, {}))
        await self.store.reconcile()
        result = self.accept(await self.request("GET", f"{self.base}/{other}", 201))
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(result["costs"][0]["status"], 2)
        self.assertGreater(float(result["costs"][0]["cost"]), 0)
        self.assertEqual(self.vendor_count, 1)

    async def test_agent_wrong_service_and_stale_lease_cannot_dispatch(self):
        ident = await self.task()
        lease = await self.store.claim("worker")
        body = dict(run_id=int(ident), lease_owner=lease.owner, fence_token=lease.fence_token, round=0)
        response = await self.client.post("/internal/v1/agents/cycle", json=body)
        self.assertEqual(response.status_code, 401)
        await self.modify(agent_run.update().where(agent_run.c.id == int(ident)).values(fence_token=lease.fence_token + 1))
        with self.assertRaises(AppError):
            await invoke(self.store, lease, self.worker)
        self.assertEqual(self.vendor_count, 0)

    async def test_agent_signed_mcp_delegation_and_multi_round_checkpoint(self):
        from blm_ai_platform.mcp_gateway import business
        from blm_ai_platform.mcp_gateway.business_api import api_tools
        from blm_ai_platform.shared.app_factory import create_service_app
        from pydantic import SecretStr
        self.tool = api_tools(self.app.state.settings)[0]
        actor = self.identity.people[201]
        actor.permissions += ["tool:" + self.tool.name + ":call", "credential:use"]
        actor.resource_access.append(dict(resource_type="connector", resource_id="1", action="use_credential", environment=1))
        current = self.accept(await self.request("GET", f"/agents/{self.ident}", 201))
        draft = current["draft"]
        draft["tools"] = [self.tool.name]
        self.accept(await self.request("PUT", f"/agents/{self.ident}/draft", 201,
            dict(lock_version=current["lock_version"], name=current["name"], description="", draft=draft)))
        self.version = self.accept(await self.request("POST", f"/agents/{self.ident}/versions", 201,
            dict(draft_lock_version=current["lock_version"] + 1)), 201)["id"]
        await self.modify(agent.update().where(agent.c.id == int(self.ident)).values(published_version_id=int(self.version)))
        gateway_settings = self.app.state.settings.model_copy(update={"internal_targets": ServiceSettings(
            service_name="platform-gateway", environment="test", storage_required=False,
            internal_targets={"mcp-gateway": dict(url="http://mcp", secret="m" * 48, scopes=["agent:tools"])}).internal_targets,
            "trusted_callers": ServiceSettings(service_name="platform-gateway", environment="test", storage_required=False,
                trusted_callers={"agent-worker": dict(secret="s" * 48, scopes=["agent:execute"]),
                    "mcp-gateway": dict(secret="p" * 48, scopes=["agent:principal:inspect"])}).trusted_callers})
        self.app.state.settings = gateway_settings
        mcp_settings = ServiceSettings(service_name="mcp-gateway", environment="test", storage_required=False,
            trusted_callers={"platform-gateway": dict(secret="m" * 48, scopes=["agent:tools"])},
            internal_targets={"platform-gateway": dict(url="http://test", secret="p" * 48, scopes=["agent:principal:inspect"])})
        mcp_settings = mcp_settings.model_copy(update={"environment": "local"})
        mcp = create_service_app("mcp-gateway", description="隔离Agent工具执行验证")
        mcp.state.settings = mcp_settings
        mcp.state.storage = self.app.state.storage
        mcp.state.internal_client = InternalServiceClient(mcp_settings, self.client)
        mcp.state.mcp_http = None
        mcp.include_router(business.router)
        mcp_http = httpx.AsyncClient(transport=httpx.ASGITransport(app=mcp), base_url="http://mcp")
        self.addAsyncCleanup(mcp_http.aclose)
        self.identity.agent_tool = InternalServiceClient(gateway_settings, mcp_http).agent_tool
        self.vendor_tools = True
        ident = await self.task()
        lease = await self.store.claim("tool_worker")
        query = AsyncMock(return_value=dict(rows=[], source="synthetic"))
        with patch.object(business, "effective_scope", AsyncMock(return_value=dict(binding=dict(id="301")))), \
            patch.object(business, "authorized_token", AsyncMock(return_value=SecretStr("synthetic"))), \
            patch.object(business, "call_api_tool", query), patch.object(business, "audit_action", AsyncMock()):
            await invoke(self.store, lease, self.worker)
            await invoke(self.store, lease, self.worker)
        await self.store.finish(lease)
        result = self.accept(await self.request("GET", f"{self.base}/{ident}", 201))
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(self.vendor_count, 2)
        self.assertEqual(len(result["costs"]), 2)
        query.assert_awaited_once()
        self.assertEqual([item["node"] for item in result["steps"]], ["model", "tool", "model"])
        metrics = self.accept(await self.request("GET", self.base + "/metrics", 201))
        self.assertEqual(metrics["status_counts"], dict(succeeded=1))
        # 工具节点同样服从候选限时；已发出但结果未知的查询不自动重发
        async def slow_tool(body):
            await asyncio.sleep(10.2)
            return dict(rows=[])
        self.vendor_count=0
        timed=await self.task("tool-node-timeout")
        timed_lease=await self.store.claim("timed_tool")
        with patch.object(self.identity,"agent_tool",side_effect=slow_tool):
            with self.assertRaises(AppError) as caught:
                await invoke(self.store,timed_lease,self.worker)
        self.assertEqual(caught.exception.code,"agent_operation_unknown")
        with self.assertRaises(AppError) as replay:
            await invoke(self.store,timed_lease,self.worker)
        self.assertEqual(replay.exception.code,"agent_operation_unknown")
        await self.store.finish(timed_lease,error_code=replay.exception.code)
        state=self.accept(await self.request("GET",f"{self.base}/{timed}",201))
        self.assertEqual(state["status"],"reconciling")
        self.assertEqual(state["costs"][0]["status"],2)
        self.assertEqual(self.vendor_count,1)

    async def test_agent_candidate_evaluation_publish_rollback_and_suite_invalidation(self):
        from blm_ai_platform.workers.agent_worker import invoke as sandbox_invoke
        factory = async_sessionmaker(self.root_engine, expire_on_commit=False)
        sandbox = RunStore(factory)
        task = await sandbox.submit_sandbox(agent_id=int(self.ident), version_id=int(self.version), initiator_user_id=201,
            request_key="eval-approval-proof", request="合成沙箱输入")
        lease = await sandbox.claim("sandbox_fixture")
        await sandbox_invoke(sandbox, lease)
        await sandbox.finish(lease)
        proposal = self.accept(await self.request("POST", f"/agents/{self.ident}/actions", 201,
            dict(run_id=task["id"], label="评测审批证据")), 201)
        reviewer = self.identity.people[202]
        reviewer.permissions += ["agent:approve", "agent:read"]
        reviewer.resource_access += [dict(resource_type="agent", resource_id=self.ident, action=action, environment=1)
            for action in ("approve", "view")]
        self.accept(await self.request("POST", f"/agents/{self.ident}/actions/{proposal['id']}/decision", 202,
            dict(proposal_hash=proposal["proposal_hash"], decision="approve", request_key="fixture-approval", reason="合成审批")))
        request = SimpleNamespace(app=self.app)
        await agent_actions.process_actions(request)
        current = self.accept(await self.request("GET", f"/agents/{self.ident}", 201))
        cases = [dict(name=category, category=category, request="合成输入：" + category, expected_text="合成回答",
            expected_error="", expected_tools=[]) for category in sorted(agent_releases.REQUIRED_CASES)]
        self.accept(await self.request("POST", f"/agents/{self.ident}/eval-suites", 201,
            dict(lock_version=current["lock_version"], cases=cases)), 201)
        proof = self.accept(await self.request("POST", f"/agents/{self.ident}/evaluations", 201,
            dict(request_key="eval-fixture", version_id=self.version, approval_action_id=proposal["id"])), 201)
        repeated = self.accept(await self.request("POST", f"/agents/{self.ident}/evaluations", 201,
            dict(request_key="eval-fixture", version_id=self.version, approval_action_id=proposal["id"])), 201)
        self.assertEqual(repeated["id"], proof["id"])
        self.assertTrue(repeated["replayed"])
        evaluator = RunStore(factory, run_mode=3)
        for _ in range(20):
            await agent_releases.process_evaluations(request)
            lease = await evaluator.claim("eval_fixture")
            if lease:
                await invoke(evaluator, lease, self.worker)
                await evaluator.finish(lease)
            results = self.accept(await self.request("GET", f"/agents/{self.ident}/evaluations", 201))
            if results["items"][0]["status"] != 1:
                break
        result = results["items"][0]
        self.assertEqual(result["status"], 2, result)
        self.assertEqual(len(result["results"]["cases"]), 6)
        current = self.accept(await self.request("GET", f"/agents/{self.ident}", 201))
        release = dict(lock_version=current["lock_version"], version_id=self.version,
            evaluation_id=proof["id"], reason="合成发布")
        self.accept(await self.request("POST", f"/agents/{self.ident}/publish", 201, release))
        # 回滚仍走同一门禁；不修改任何旧任务的版本
        await self.modify(agent.update().where(agent.c.id == int(self.ident)).values(published_version_id=999))
        current = self.accept(await self.request("GET", f"/agents/{self.ident}", 201))
        self.accept(await self.request("POST", f"/agents/{self.ident}/publish", 201,
            {**release, "lock_version": current["lock_version"], "reason": "合成回滚"}))
        current = self.accept(await self.request("GET", f"/agents/{self.ident}", 201))
        self.accept(await self.request("POST", f"/agents/{self.ident}/eval-suites", 201,
            dict(lock_version=current["lock_version"], cases=cases)), 201)
        current = self.accept(await self.request("GET", f"/agents/{self.ident}", 201))
        self.accept(await self.request("POST", f"/agents/{self.ident}/publish", 201,
            {**release, "lock_version": current["lock_version"]}), 409)


def load_tests(loader, tests, pattern):
    # 第一期间接夹具中的网关用例由原模块单独运行，不重复统计
    return TestSuite(AgentRuntimeMySQLTests(name) for name in loader.getTestCaseNames(AgentRuntimeMySQLTests)
        if name.startswith("test_agent_"))


async def process_fixture():
    """仅用于随机隔离库的真实进程中断与恢复；凭据不进入命令行。"""
    from blm_ai_platform.shared.settings import MySQLSettings
    from blm_ai_platform.workers.agent_store import Lease
    body = json.loads(os.environ["BLM_FORMAL_PROCESS_FIXTURE"])
    assert body["mysql"]["host"] == "127.0.0.1" and body["mysql"]["database"].startswith("blm_ai_platform_test_")
    engine = create_mysql_engine(MySQLSettings(**body["mysql"]))
    try:
        settings = ServiceSettings(service_name="agent-worker", environment="test", storage_required=False,
            internal_targets={"platform-gateway": dict(url=f"http://127.0.0.1:{body['port']}", secret="s" * 48, scopes=["agent:execute"])})
        async with httpx.AsyncClient(trust_env=False) as http:
            client = InternalServiceClient(settings, http)
            store = RunStore(async_sessionmaker(engine, expire_on_commit=False), run_mode=1)
            lease = Lease(body["run_id"], body["owner"], body["fence"])
            await invoke(store, lease, client)
            if body["crash"]:
                os._exit(23)
            await store.finish(lease)
    finally:
        await engine.dispose()
