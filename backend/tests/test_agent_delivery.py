"""第二期审批、评测发布与正式任务的隔离MySQL回归"""

from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker

from test_agents import AgentMySQLFixture
from blm_ai_platform.platform_gateway import agent_actions, agent_tasks, agent_releases
from blm_ai_platform.platform_gateway.agent_delivery_models import action, receipt, operation, evaluation, eval_suite
from blm_ai_platform.platform_gateway.agent_models import agent, agent_version
from blm_ai_platform.platform_gateway.agent_policy import enforce_task_budget
from blm_ai_platform.platform_gateway.agent_runtime_models import agent_run, agent_event, agent_outbox
from blm_ai_platform.shared.db.connection import create_mysql_engine
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.workers.agent_store import RunStore
from blm_ai_platform.workers.checkpoint_models import step, checkpoint, pending_write


class AgentBudgetTests(TestCase):
    def test_combined_settled_and_unknown_reservations_count_toward_all_limits(self):
        limits = dict(currency=1, max_cost="1", max_model_calls=2, max_tokens=1000)
        rows = [dict(status=1, reserved_amount=Decimal("0.6"), cost_amount=0, prompt_tokens=0,
            completion_tokens=0, price_snapshot=dict(token_bound=700))]
        enforce_task_budget(limits, rows, amount=Decimal("0.4"), currency=1, tokens=300)
        for changes in [dict(amount=Decimal("0.400001")), dict(tokens=301), dict(currency=2)]:
            with self.subTest(changes=changes), self.assertRaises(AppError):
                enforce_task_budget(limits, rows, **{**dict(amount=Decimal("0.4"), currency=1, tokens=300), **changes})
        with self.assertRaises(AppError):
            enforce_task_budget({**limits, "max_model_calls": 1}, rows, amount=Decimal(0), currency=1, tokens=0)

    def test_missing_or_skip_evidence_never_passes_release(self):
        for value in (None, dict(status=1), dict(status=3)):
            with self.subTest(value=value), self.assertRaises(AppError):
                agent_releases.require_gate(value, artifact_hash="a", suite_id=1, suite_hash="b", environment=1, now=datetime.now())


class AgentDeliveryMySQLTests(AgentMySQLFixture):
    @classmethod
    async def create_runtime_user(cls):
        await super().create_runtime_user()
        engine = create_mysql_engine(cls.root_settings.model_copy(update={"database": cls.database}))
        try:
            async with engine.begin() as db:
                for name in ("20261228_0030_agent_grants.sql", "20261228_agent_sandbox_grants.sql", "20261228_0032_agent_grants.sql"):
                    for line in (Path(__file__).resolve().parents[1] / "sql" / name).read_text(encoding="utf-8").splitlines():
                        if line.startswith("GRANT ") and "'blmai_platform'@'localhost'" in line:
                            await db.execute(sa.text(line.rstrip(";").replace("`blm_ai_platform`", f"`{cls.database}`")
                                .replace("'blmai_platform'", f"'{cls.runtime_user}'")))
        finally:
            await engine.dispose()

    async def asyncSetUp(self):
        await super().asyncSetUp()
        async with self.root_engine.begin() as db:
            for table in (receipt, action, operation, evaluation, eval_suite, pending_write, checkpoint, step,
                agent_outbox, agent_event, agent_run):
                await db.execute(table.delete())
            await db.execute(sa.text("UPDATE alembic_version SET version_num='20261228_0032'"))
        for router in (agent_actions.router, agent_tasks.router, agent_releases.router):
            self.app.include_router(router)
        self.app.state.settings.agent_sandbox_enabled = True
        self.app.state.settings.agent_runtime_enabled = True
        self.ident = await self.prepared()
        self.version = self.accept(await self.request("POST", f"/agents/{self.ident}/versions", 201,
            dict(draft_lock_version=1)), 201)["id"]
        self.allow(self.ident, 202)
        for uid in (201, 202):
            self.identity.people[uid].resource_access.extend(dict(resource_type="agent", resource_id=self.ident,
                action=name, environment=1) for name in ("run", "publish", "approve"))
        async def principal(uid):
            return self.identity.people[uid]
        self.identity.get_key_principal = principal
        self.store = RunStore(self.app.state.storage.session_factory)
        self.root_store = RunStore(async_sessionmaker(self.root_engine))
        self.req = SimpleNamespace(app=self.app)
        self.base = f"/agents/{self.ident}"

    async def proposal(self, *, outcome="success", key="approval"):
        task = await self.store.submit_sandbox(agent_id=int(self.ident), version_id=int(self.version),
            initiator_user_id=201, request_key=key, request="合成沙箱数据")
        lease = await self.root_store.claim("fixture")
        await self.root_store.finish(lease)
        value = self.accept(await self.request("POST", self.base + "/actions", 201,
            dict(run_id=task["id"], label="合成动作", outcome=outcome)), 201)
        return task["id"], value

    async def decision(self, proposal, uid=202, **changes):
        return await self.request("POST", f"{self.base}/actions/{proposal['id']}/decision", uid,
            {**dict(proposal_hash=proposal["proposal_hash"], decision="approve", request_key="decision", reason="合成审批"), **changes})

    async def test_self_approval_tampering_and_cross_user_visibility_are_denied(self):
        _, item = await self.proposal()
        self.accept(await self.decision(item, 201), 403)
        self.accept(await self.decision(item, proposal_hash="0" * 64), 409)
        actor = self.identity.people[202]
        actor.permissions = ["agent:read", "agent:run"]
        self.assertEqual(self.accept(await self.request("GET", self.base + "/actions", 202))["items"], [])
        self.accept(await self.decision(item), 403)

    async def test_approved_action_executes_once_and_retry_is_idempotent(self):
        run_id, item = await self.proposal()
        self.accept(await self.decision(item))
        self.accept(await self.decision(item))
        await agent_actions.process_actions(self.req)
        await agent_actions.process_actions(self.req)
        async with self.root_engine.connect() as db:
            self.assertEqual(await db.scalar(sa.select(sa.func.count()).select_from(receipt)), 1)
            self.assertEqual(await db.scalar(sa.select(agent_run.c.status).where(agent_run.c.id == int(run_id))), 3)
        self.accept(await self.decision(item, request_key="different"), 409)

    async def test_receipt_lost_is_visible_then_recovered_without_duplicate_effect(self):
        run_id, item = await self.proposal(outcome="receipt_lost")
        self.accept(await self.decision(item))
        await agent_actions.process_actions(self.req)
        async with self.root_engine.connect() as db:
            self.assertEqual(await db.scalar(sa.select(agent_run.c.status).where(agent_run.c.id == int(run_id))), 8)
        await agent_actions.process_actions(self.req)
        async with self.root_engine.connect() as db:
            self.assertEqual(await db.scalar(sa.select(agent_run.c.status).where(agent_run.c.id == int(run_id))), 3)
            self.assertEqual(await db.scalar(sa.select(sa.func.count()).select_from(receipt)), 1)

    async def test_rejection_and_expiry_never_create_a_receipt(self):
        _, item = await self.proposal()
        self.accept(await self.decision(item, decision="reject"))
        await agent_actions.process_actions(self.req)
        _, second = await self.proposal(key="expired")
        await self.modify(action.update().where(action.c.id == int(second["id"])).values(expires_at=datetime(1970, 1, 1)))
        self.accept(await self.decision(second), 409)
        await agent_actions.process_actions(self.req)
        async with self.root_engine.connect() as db:
            self.assertEqual(await db.scalar(sa.select(sa.func.count()).select_from(receipt)), 0)
            self.assertEqual(await db.scalar(sa.select(action.c.status).where(action.c.id == int(second["id"]))), 4)

    async def test_revocation_after_approval_prevents_execution(self):
        _, item = await self.proposal()
        self.accept(await self.decision(item))
        self.identity.people[202].permissions = ["agent:read", "agent:run"]
        self.identity.people[202].resource_access = []
        await agent_actions.process_actions(self.req)
        async with self.root_engine.connect() as db:
            self.assertEqual(await db.scalar(sa.select(sa.func.count()).select_from(receipt)), 0)
            self.assertEqual(await db.scalar(sa.select(action.c.status)), 4)

    async def test_formal_tasks_require_published_version_and_cannot_supply_identity(self):
        body = dict(request_key="formal", request="合成只读任务")
        self.accept(await self.request("POST", self.base + "/runs", 201, body), 409)
        await self.modify(agent.update().where(agent.c.id == int(self.ident)).values(status=1, published_version_id=int(self.version)))
        result = self.accept(await self.request("POST", self.base + "/runs", 201, body), 201)
        replay = self.accept(await self.request("POST", self.base + "/runs", 201, body), 201)
        self.assertEqual(result["id"], replay["id"])
        self.assertTrue(replay["replayed"])
        self.accept(await self.request("POST", self.base + "/runs", 201, {**body, "initiator_user_id": "202"}), 422)
        self.accept(await self.request("GET", self.base + "/runs/" + result["id"], 202), 404)
        self.assertEqual(self.accept(await self.request("GET", self.base + "/runs", 202))["total"], 0)
        self.assertIsNone(await self.root_store.claim("sandbox_cannot_claim_formal"))

    async def test_disabled_agent_stops_new_tasks_but_preserves_history(self):
        await self.modify(agent.update().where(agent.c.id == int(self.ident)).values(status=1, published_version_id=int(self.version)))
        result = self.accept(await self.request("POST", self.base + "/runs", 201, dict(request_key="formal", request="合成输入")), 201)
        detail = self.accept(await self.request("GET", self.base, 201))
        self.accept(await self.request("POST", self.base + "/disable", 201, dict(lock_version=detail["lock_version"], reason="合成停用")))
        self.accept(await self.request("POST", self.base + "/runs", 201, dict(request_key="next", request="合成输入")), 409)
        self.accept(await self.request("GET", self.base + "/runs/" + result["id"], 201))

    async def test_empty_suite_and_missing_gate_cannot_publish(self):
        detail = self.accept(await self.request("GET", self.base, 201))
        self.accept(await self.request("POST", self.base + "/eval-suites", 201,
            dict(lock_version=detail["lock_version"], cases=[])), 422)
        self.accept(await self.request("POST", self.base + "/publish", 201, dict(lock_version=detail["lock_version"],
            version_id=self.version, evaluation_id="1", reason="合成发布")), 409)

    async def test_readonly_evaluation_without_approval_and_auto_report_rechecks_pricing(self):
        cases = [dict(name=category, category=category, request="合成问题", expected_text="合成回答")
            for category in ("normal", "permission_denied")]
        detail = self.accept(await self.request("GET", self.base, 201))
        self.accept(await self.request("POST", self.base + "/eval-suites", 201,
            dict(lock_version=detail["lock_version"], cases=cases)), 201)
        body = dict(request_key="without_approval", version_id=self.version)
        queued = self.accept(await self.request("POST", self.base + "/evaluations", 201, body), 201)
        replay = self.accept(await self.request("POST", self.base + "/evaluations", 201, body), 201)
        self.assertEqual(queued["id"], replay["id"])
        detail = self.accept(await self.request("GET", self.base, 201))
        release = dict(lock_version=detail["lock_version"], version_id=self.version, reason="合成发布")
        self.accept(await self.request("POST", self.base + "/publish", 201, release), 409)
        self.identity.people[201].permissions.append("model:invoke")
        # 人工构造报告仅验证选择与门禁，不代表模型质量通过。
        await self.modify(evaluation.update().where(evaluation.c.id == int(queued["id"])).values(
            status=2, results=dict(cases=[dict(name=c["name"], passed=True) for c in cases])))
        denied = self.accept(await self.request("POST", self.base + "/publish", 201, release), 403)
        self.assertEqual(denied["error"]["code"], "price_not_configured")

    async def test_same_snapshot_reuses_version_and_null_limits_inherit_policy(self):
        self.accept(await self.request("PUT", self.base + "/draft", 201, self.draft_body(2)))
        reused = self.accept(await self.request("POST", self.base + "/versions", 201, dict(draft_lock_version=3)), 201)
        self.assertTrue(reused["reused"])
        self.assertEqual(reused["id"], self.version)
        defaults = dict(max_tokens=120, max_cost="2", currency=1, run_timeout_seconds=90,
            node_timeout_seconds=15, approval_ttl_seconds=60)
        self.app.state.settings.agent_default_limits = defaults
        body = self.draft_body(3)
        for key in defaults:
            if key != "currency":
                body["draft"]["limits"][key] = None
        self.accept(await self.request("PUT", self.base + "/draft", 201, body))
        saved = self.accept(await self.request("POST", self.base + "/versions", 201, dict(draft_lock_version=4)), 201)
        snapshot = self.accept(await self.request("GET", self.base + "/versions/" + saved["id"], 201))
        for key, value in defaults.items():
            self.assertEqual(snapshot["artifact"]["limits"][key], value)
        body = self.draft_body(saved["lock_version"])
        body["draft"]["limits"]["currency"] = 2
        body["draft"]["limits"]["max_cost"] = None
        self.accept(await self.request("PUT", self.base + "/draft", 201, body))
        self.accept(await self.request("POST", self.base + "/versions", 201,
            dict(draft_lock_version=saved["lock_version"] + 1)), 422)
