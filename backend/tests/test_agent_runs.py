"""沙箱任务HTTP、取消和超时收尾；真实隔离MySQL，身份服务使用替身"""

import asyncio
from pathlib import Path
from unittest.mock import patch

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker

from test_agents import AgentMySQLFixture
from blm_ai_platform.platform_gateway import agent_runs
from blm_ai_platform.platform_gateway.agent_runtime_models import agent_event, agent_outbox, agent_run
from blm_ai_platform.shared.db.connection import create_mysql_engine
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.workers.agent_store import RunStore
from blm_ai_platform.workers.checkpoint_models import checkpoint, pending_write, step


class SandboxRunMySQLTests(AgentMySQLFixture):
    @classmethod
    async def create_runtime_user(cls):
        await super().create_runtime_user()
        engine = create_mysql_engine(cls.root_settings.model_copy(update={"database": cls.database}))
        try:
            async with engine.begin() as db:
                for name in ("20261228_0030_agent_grants.sql", "20261228_agent_sandbox_grants.sql"):
                    for line in (Path(__file__).resolve().parents[1] / "sql" / name).read_text(encoding="utf-8").splitlines():
                        if line.startswith("GRANT ") and "'blmai_platform'@'localhost'" in line:
                            await db.execute(sa.text(line.rstrip(";").replace("`blm_ai_platform`", f"`{cls.database}`")
                                .replace("'blmai_platform'", f"'{cls.runtime_user}'")))
        finally:
            await engine.dispose()

    async def asyncSetUp(self):
        await super().asyncSetUp()
        async with self.root_engine.begin() as db:
            for table in (pending_write, checkpoint, step, agent_outbox, agent_event, agent_run):
                await db.execute(table.delete())
        self.app.include_router(agent_runs.router)
        self.app.state.settings.agent_sandbox_enabled = True
        self.ident = await self.prepared()
        self.version = self.accept(await self.request("POST", f"/agents/{self.ident}/versions", 201,
            dict(draft_lock_version=1)), 201)["id"]
        for uid in (201, 202):
            self.allow(self.ident, uid)
            self.identity.people[uid].resource_access.append(dict(resource_type="agent", resource_id=self.ident,
                action="run", environment=1))
        await self.modify(sa.text("UPDATE alembic_version SET version_num='20261228_0032'"))
        self.base = f"/agents/{self.ident}/sandbox-runs"
        self.store = RunStore(async_sessionmaker(self.root_engine))

    def payload(self, key="sandbox-http"):
        return dict(version_id=self.version, request_key=key, request="合成沙箱输入")

    async def submit(self, key="sandbox-http"):
        return self.accept(await self.request("POST", self.base, 201, self.payload(key)), 201)["id"]

    async def test_independent_feature_schema_and_run_authorization_are_required(self):
        self.app.state.settings.agent_sandbox_enabled = False
        self.accept(await self.request("POST", self.base, 201, self.payload()), 404)
        self.app.state.settings.agent_sandbox_enabled = True
        await self.modify(sa.text("UPDATE alembic_version SET version_num='20261228_0029'"))
        self.accept(await self.request("GET", self.base, 201), 503)
        await self.modify(sa.text("UPDATE alembic_version SET version_num='20261228_0032'"))
        actor = self.identity.people[201]
        actor.resource_access = [item for item in actor.resource_access if item["action"] != "run"]
        self.accept(await self.request("POST", self.base, 201, self.payload()), 403)
        actor.resource_access.append(dict(resource_type="agent", resource_id=self.ident, action="run", environment=3))
        self.accept(await self.request("POST", self.base, 201, self.payload()), 403)

    async def test_request_identity_mode_and_blank_inputs_cannot_be_supplied(self):
        for extra in (dict(initiator_user_id="202"), dict(run_mode=1), dict(request=" "), dict(version_id=str(2**63))):
            self.accept(await self.request("POST", self.base, 201, {**self.payload(), **extra}), 422)
        response = await self.client.post("/api/v1" + self.base, json=self.payload(),
            cookies={"blm_session": self.cookies[201]})
        self.accept(response, 403)

    async def test_submission_replay_cannot_replace_input_and_refresh_does_not_submit(self):
        ident = await self.submit()
        result = self.accept(await self.request("POST", self.base, 201, self.payload()), 201)
        self.assertTrue(result["replayed"])
        self.assertEqual(result["id"], ident)
        self.accept(await self.request("POST", self.base, 201, {**self.payload(), "request": "不同输入"}), 409)
        for _ in range(2):
            result = self.accept(await self.request("GET", f"{self.base}/{ident}", 201))
            self.assertEqual(result["status"], "queued")
        async with self.root_engine.connect() as db:
            self.assertEqual(await db.scalar(sa.select(sa.func.count()).select_from(agent_run)), 1)
            self.assertEqual(await db.scalar(sa.select(sa.func.count()).select_from(agent_outbox)), 1)

    async def test_task_list_details_events_and_cancel_are_owner_scoped(self):
        ident = await self.submit()
        self.assertEqual(self.accept(await self.request("GET", self.base, 202))["total"], 0)
        for suffix, method, body in (("", "GET", None), ("/events", "GET", None), ("/cancel", "POST", {})):
            self.accept(await self.request(method, f"{self.base}/{ident}{suffix}", 202, body), 404)
        self.identity.people[201].permissions = ["agent:read"]
        self.identity.people[201].resource_access = []
        self.accept(await self.request("GET", f"{self.base}/{ident}", 201), 403)

    async def test_queued_cancellation_is_idempotent_and_reconciles_without_claim(self):
        ident = await self.submit()
        for _ in range(2):
            result = self.accept(await self.request("POST", f"{self.base}/{ident}/cancel", 201, {}))
            self.assertTrue(result["cancel_requested"])
        self.assertIsNone(await self.store.claim("worker"))
        self.assertEqual(await self.store.reconcile(), 1)
        self.assertEqual(await self.store.reconcile(), 0)
        result = self.accept(await self.request("GET", f"{self.base}/{ident}", 201))
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual([event["type"] for event in result["events"]],
            ["run.created", "run.cancel_requested", "run.cancelled"])

    async def test_running_cancellation_prevents_old_worker_submitting_results(self):
        ident = await self.submit()
        lease = await self.store.claim("worker")
        self.accept(await self.request("POST", f"{self.base}/{ident}/cancel", 201, {}))
        with self.assertRaises(AppError):
            await self.store.finish(lease)
        await self.store.reconcile()
        with self.assertRaises(AppError):
            await self.store.renew(lease)
        self.assertEqual(self.accept(await self.request("GET", f"{self.base}/{ident}", 201))["status"], "cancelled")

    async def test_deadline_reconciliation_invalidates_active_lease_and_never_touches_formal(self):
        queued = await self.submit()
        lease = await self.store.claim("worker")
        formal = await self.submit("formal-placeholder")
        await self.modify(agent_run.update().where(agent_run.c.id == int(formal)).values(run_mode=1))
        await self.modify(agent_run.update().values(deadline_at=sa.text("'1970-01-01 00:00:00'")))
        self.assertEqual(await self.store.reconcile(), 1)
        self.assertEqual(self.accept(await self.request("GET", f"{self.base}/{queued}", 201))["error_code"], "agent_run_timeout")
        with self.assertRaises(AppError):
            await self.store.finish(lease)
        async with self.root_engine.connect() as db:
            self.assertEqual(await db.scalar(sa.select(agent_run.c.status).where(agent_run.c.id == int(formal))), 1)

    async def test_reconciliation_and_cancel_roll_back_when_event_write_fails(self):
        ident = await self.submit()
        with patch.object(RunStore, "_event", side_effect=RuntimeError("synthetic event failure")):
            with self.assertRaises(RuntimeError):
                await self.request("POST", f"{self.base}/{ident}/cancel", 201, {})
        self.assertFalse(self.accept(await self.request("GET", f"{self.base}/{ident}", 201))["cancel_requested"])
        await self.modify(agent_run.update().values(deadline_at=sa.text("'1970-01-01 00:00:00'")))
        with patch.object(self.store, "_event", side_effect=RuntimeError("synthetic event failure")), self.assertRaises(RuntimeError):
            await self.store.reconcile()
        self.assertEqual(self.accept(await self.request("GET", f"{self.base}/{ident}", 201))["status"], "queued")

    async def test_simultaneous_completion_and_cancellation_leave_one_terminal_event(self):
        ident = await self.submit()
        lease = await self.store.claim("worker")
        results = await asyncio.gather(self.request("POST", f"{self.base}/{ident}/cancel", 201, {}),
            self.store.finish(lease), return_exceptions=True)
        self.assertTrue(all(not isinstance(value, Exception) or isinstance(value, AppError) for value in results))
        await self.store.reconcile()
        result = self.accept(await self.request("GET", f"{self.base}/{ident}", 201))
        self.assertIn(result["status"], {"succeeded", "cancelled"})
        self.assertEqual(len([e for e in result["events"] if e["type"] in {"run.completed", "run.cancelled"}]), 1)

    async def test_sse_revocation_stops_content_and_terminal_reconnect_only_reads(self):
        ident = await self.submit()
        async def revoke(_):
            self.identity.people[201].permissions = ["agent:read"]
            self.identity.people[201].resource_access = []
        with patch.object(agent_runs.asyncio, "sleep", side_effect=revoke):
            response = await self.request("GET", f"{self.base}/{ident}/events", 201)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.text.count("event: run.snapshot"), 1)
        self.assertIn("event: access.revoked", response.text)
        self.allow(self.ident)
        await self.store.finish(await self.store.claim("worker"))
        response = await self.request("GET", f"{self.base}/{ident}/events", 201)
        self.assertIn('"status": "succeeded"', response.text)
        self.assertEqual(self.accept(await self.request("GET", self.base, 201))["total"], 1)

    async def test_platform_account_cannot_rewrite_status_or_read_checkpoint(self):
        await self.submit()
        async with self.engine.begin() as db:
            for statement in (agent_run.update().values(status=3), sa.select(checkpoint)):
                with self.assertRaises(sa.exc.DBAPIError):
                    await db.execute(statement)
