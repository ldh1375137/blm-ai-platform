"""M2首段真实MySQL故障窗口、并发与fencing；不调用模型或外部业务。"""

import asyncio
from dataclasses import replace
from unittest.mock import patch

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker

from test_agents import AgentMySQLFixture
from blm_ai_platform.platform_gateway.agent_runtime_models import agent_run, agent_event, agent_outbox
from blm_ai_platform.platform_gateway.agent_models import agent_version
from blm_ai_platform.shared.db.connection import create_mysql_engine
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.workers.agent_store import RunStore


class DispatchMySQLTests(AgentMySQLFixture):
    @classmethod
    async def create_runtime_user(cls):
        await super().create_runtime_user()
        engine = create_mysql_engine(cls.root_settings.model_copy(update={"database": cls.database}))
        try:
            async with engine.begin() as db:
                for table, rights in [(agent_run, "SELECT, INSERT, UPDATE"), (agent_event, "SELECT, INSERT"),
                    (agent_outbox, "SELECT, INSERT, UPDATE")]:
                    await db.execute(sa.text(f"GRANT {rights} ON `{cls.database}`.`{table.name}` TO '{cls.runtime_user}'@'localhost'"))
        finally:
            await engine.dispose()

    async def asyncSetUp(self):
        await super().asyncSetUp()
        async with self.root_engine.begin() as db:
            for table in (agent_outbox, agent_event, agent_run):
                await db.execute(table.delete())
            await db.execute(sa.text("UPDATE alembic_version SET version_num='20261228_0030'"))
        self.ident = await self.prepared()
        self.version = self.accept(await self.request("POST", f"/agents/{self.ident}/versions", 201,
            dict(draft_lock_version=1)), 201)["id"]
        self.store = RunStore(async_sessionmaker(self.engine))

    async def submit(self, key="same-request", request="合成输入", user=201):
        return await self.store.submit_sandbox(agent_id=int(self.ident), version_id=int(self.version),
            initiator_user_id=user, request_key=key, request=request)

    async def totals(self):
        async with self.root_engine.connect() as db:
            return [await db.scalar(sa.select(sa.func.count()).select_from(table))
                for table in (agent_run, agent_event, agent_outbox)]

    async def expire_lease(self):
        await self.modify(agent_run.update().values(lease_until=sa.text("'1970-01-01 00:00:00'")))

    async def test_concurrent_submission_is_idempotent_and_inputs_cannot_change(self):
        results = await asyncio.gather(self.submit(), self.submit())
        self.assertEqual(results[0]["id"], results[1]["id"])
        self.assertEqual(sorted(r["replayed"] for r in results), [False, True])
        self.assertEqual(await self.totals(), [1, 1, 1])
        with self.assertRaises(AppError) as caught:
            await self.submit(request="变化")
        self.assertEqual(caught.exception.code, "agent_request_key_conflict")
        self.assertNotEqual((await self.submit(user=202))["id"], results[0]["id"])

    async def test_run_event_outbox_roll_back_together(self):
        original = self.store._event
        async def crash(*args):
            await original(*args)
            raise RuntimeError("synthetic crash after event")
        with patch.object(self.store, "_event", side_effect=crash), self.assertRaises(RuntimeError):
            await self.submit()
        self.assertEqual(await self.totals(), [0, 0, 0])

    async def test_only_one_worker_can_claim_and_new_store_sees_persisted_run(self):
        submitted = await self.submit()
        other = RunStore(async_sessionmaker(self.engine))
        results = await asyncio.gather(self.store.claim("worker-a"), other.claim("worker-b"))
        leases = [lease for lease in results if lease is not None]
        self.assertEqual(len(leases), 1)
        self.assertEqual(str(leases[0].run_id), submitted["id"])
        self.assertEqual(leases[0].fence_token, 1)

    async def test_expired_worker_cannot_renew_or_finish_after_takeover(self):
        await self.submit()
        first = await self.store.claim("worker-a")
        await self.expire_lease()
        second = await self.store.claim("worker-b")
        self.assertEqual(second.fence_token, first.fence_token + 1)
        for operation in (self.store.renew(first), self.store.finish(first),
            self.store.finish(replace(second, owner="forged-worker"))):
            with self.assertRaises(AppError) as caught:
                await operation
            self.assertEqual(caught.exception.code, "agent_lease_lost")
        await self.store.renew(second)
        await self.store.finish(second)
        async with self.root_engine.connect() as db:
            events = (await db.execute(sa.select(agent_event.c.sequence, agent_event.c.event_type)
                .order_by(agent_event.c.sequence))).all()
        self.assertEqual(events, [(1, "run.created"), (2, "run.started"), (3, "run.started"), (4, "run.completed")])

    async def test_expired_unclaimed_cancelled_and_formal_runs_are_not_executed(self):
        await self.submit()
        for changes in [dict(deadline_at=sa.text("'1970-01-01 00:00:00'")), dict(cancel_requested=1), dict(run_mode=1)]:
            await self.modify(agent_run.update().values(**changes))
            self.assertIsNone(await self.store.claim("worker"))
            await self.modify(agent_run.update().values(deadline_at=sa.func.date_add(sa.func.utc_timestamp(), sa.text("INTERVAL 60 SECOND")), cancel_requested=0, run_mode=2))

    async def test_terminal_state_and_event_rollback_together_and_cannot_finish_twice(self):
        await self.submit()
        lease = await self.store.claim("worker")
        with patch.object(self.store, "_event", side_effect=RuntimeError("synthetic event insert failure")), self.assertRaises(RuntimeError):
            await self.store.finish(lease)
        async with self.root_engine.connect() as db:
            self.assertEqual(await db.scalar(sa.select(agent_run.c.status)), 2)
            self.assertEqual(await db.scalar(sa.select(agent_run.c.event_sequence)), 2)
        await self.store.finish(lease, error_code="sandbox_failure")
        with self.assertRaises(AppError):
            await self.store.finish(lease)
        self.assertEqual(await self.totals(), [1, 3, 1])

    async def test_outbox_redelivery_and_old_acknowledgement_fencing(self):
        await self.submit()
        first = (await self.store.claim_outbox())[0]
        self.assertEqual(await self.store.claim_outbox(), [])
        await self.modify(agent_outbox.update().values(next_attempt_at=sa.text("'1970-01-01 00:00:00'")))
        second = (await self.store.claim_outbox())[0]
        self.assertFalse(await self.store.acknowledge(first["id"], first["token"]))
        self.assertTrue(await self.store.acknowledge(second["id"], second["token"]))
        self.assertFalse(await self.store.acknowledge(second["id"], second["token"]))
        self.assertEqual(await self.store.claim_outbox(), [])

    async def test_outbox_retries_are_bounded_and_remaining_work_is_visible(self):
        await self.submit()
        await self.store.claim_outbox(max_attempts=1)
        await self.modify(agent_outbox.update().values(next_attempt_at=sa.text("'1970-01-01 00:00:00'")))
        self.assertEqual(await self.store.claim_outbox(max_attempts=1), [])
        async with self.root_engine.connect() as db:
            self.assertEqual(await db.scalar(sa.select(agent_outbox.c.status)), 3)
        self.assertIsNotNone(await self.store.claim("recovery-worker"))

    async def test_hash_and_runtime_schema_are_checked_before_inserting_a_run(self):
        await self.modify(agent_version.update().values(artifact_hash="0" * 64))
        with self.assertRaises(AppError) as caught:
            await self.submit()
        self.assertEqual(caught.exception.code, "agent_artifact_invalid")
        await self.modify(sa.text("UPDATE alembic_version SET version_num='20261228_0029'"))
        with self.assertRaises(AppError) as caught:
            await self.submit()
        self.assertEqual(caught.exception.code, "agent_runtime_migration_required")
        self.assertEqual(await self.totals(), [0, 0, 0])

    async def test_event_updates_are_denied_by_runtime_account(self):
        await self.submit()
        async with self.engine.begin() as db:
            with self.assertRaises(sa.exc.DBAPIError) as caught:
                await db.execute(agent_event.update().values(event_type="forged"))
            self.assertEqual(caught.exception.orig.args[0], 1142)
