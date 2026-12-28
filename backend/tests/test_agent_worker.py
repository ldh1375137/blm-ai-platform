"""真实LangGraph/MySQL、受限独立账号与进程中断恢复；不调用模型或业务接口。"""

import asyncio
from importlib.util import find_spec
import json
import os
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker

from test_agents import AgentMySQLFixture
from blm_ai_platform.platform_gateway.agent_runtime_models import agent_run, agent_event, agent_outbox
from blm_ai_platform.shared.db.connection import create_mysql_engine
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.workers.agent_store import RunStore
from blm_ai_platform.workers.checkpoint_models import checkpoint, pending_write, step

HAS_GRAPH = find_spec("langgraph") is not None
if HAS_GRAPH:
    from langgraph.checkpoint.base import empty_checkpoint
    from blm_ai_platform.workers.agent_worker import execute, require_runtime
    from blm_ai_platform.workers.mysql_checkpoint import MySQLCheckpointSaver


@unittest.skipUnless(HAS_GRAPH, "需要agent-worker可选运行时")
class WorkerMySQLTests(AgentMySQLFixture):
    @classmethod
    async def create_runtime_user(cls):
        await super().create_runtime_user()
        cls.worker_user = cls.runtime_user + "_w"
        cls.addClassCleanup(cls.cleanup_worker)
        engine = create_mysql_engine(cls.root_settings.model_copy(update={"database": cls.database}))
        try:
            async with engine.begin() as db:
                await db.execute(sa.text("CREATE USER :user@'localhost' IDENTIFIED BY :password"),
                    dict(user=cls.worker_user, password=cls.runtime_password.get_secret_value()))
                cls.owns_worker = True
                for table, rights in [(agent_run, "SELECT, INSERT, UPDATE"), (agent_event, "SELECT, INSERT"),
                    (agent_outbox, "SELECT, INSERT")]:
                    await db.execute(sa.text(f"GRANT {rights} ON `{cls.database}`.`{table.name}` TO '{cls.runtime_user}'@'localhost'"))
                for filename in ("20261228_0030_agent_grants.sql", "20261228_0031_agent_grants.sql"):
                    for line in (Path(__file__).resolve().parents[1] / "sql" / filename).read_text(encoding="utf-8").splitlines():
                        if line.startswith("GRANT ") and "'blmai_agent_worker'@'localhost'" in line:
                            await db.execute(sa.text(line.rstrip(";").replace("`blm_ai_platform`", f"`{cls.database}`")
                                .replace("'blmai_agent_worker'", f"'{cls.worker_user}'")))
        finally:
            await engine.dispose()

    @classmethod
    def cleanup_worker(cls):
        async def cleanup():
            if not getattr(cls, "owns_worker", False):
                return
            if not re.fullmatch(r"blmai_test_[a-f0-9]{12}_w", cls.worker_user):
                raise RuntimeError("拒绝清理非测试worker账号")
            engine = create_mysql_engine(cls.root_settings)
            try:
                async with engine.begin() as db:
                    await db.execute(sa.text(f"DROP USER '{cls.worker_user}'@'localhost'"))
            finally:
                await engine.dispose()
        asyncio.run(cleanup())

    async def asyncSetUp(self):
        await super().asyncSetUp()
        async with self.root_engine.begin() as db:
            for table in (step, pending_write, checkpoint, agent_outbox, agent_event, agent_run):
                await db.execute(table.delete())
            await db.execute(sa.text("UPDATE alembic_version SET version_num='20261228_0032'"))
        ident = await self.prepared()
        candidate = self.accept(await self.request("POST", f"/agents/{ident}/versions", 201,
            dict(draft_lock_version=1)), 201)["id"]
        platform_store = RunStore(async_sessionmaker(self.engine))
        self.run_id = int((await platform_store.submit_sandbox(agent_id=int(ident), version_id=int(candidate),
            initiator_user_id=201, request_key="worker-case", request="合成输入"))["id"])
        self.worker_settings = self.root_settings.model_copy(update={"database": self.database,
            "username": self.worker_user, "password": self.runtime_password})
        self.worker_engine = create_mysql_engine(self.worker_settings)
        self.addAsyncCleanup(self.worker_engine.dispose)
        self.store = RunStore(async_sessionmaker(self.worker_engine))
        require_runtime()

    async def saver(self):
        lease = await self.store.claim("first-worker")
        return MySQLCheckpointSaver(self.store, lease)

    async def scalar(self, query):
        async with self.root_engine.connect() as db:
            return await db.scalar(query)

    async def start_process(self, pause=""):
        environment = os.environ.copy()
        environment.pop("BLM_ACCESS_TEST_MYSQL", None)
        settings = self.worker_settings.model_dump(mode="json")
        settings["password"] = self.runtime_password.get_secret_value()
        environment["BLM_AGENT_WORKER_MYSQL"] = json.dumps(settings)
        if pause:
            code = '''import asyncio, sys
from blm_ai_platform.workers import agent_worker as worker
from blm_ai_platform.workers.mysql_checkpoint import MySQLCheckpointSaver as Saver
original = getattr(Saver, METHOD)
async def held(self, *args, **kwargs):
    result = await original(self, *args, **kwargs)
    ready = bool(args[1]["channel_values"].get("result")) if FINAL else ((args[1]["channel_values"].get("facts") and not args[1]["channel_values"].get("result")) if METHOD == "aput" else any(c == "facts" for c, v in args[1]))
    if ready:
        print("READY", flush=True)
        await asyncio.Event().wait()
    return result
setattr(Saver, METHOD, held)
sys.argv = ["worker", "--sandbox", "--once", "--lease-seconds", "3"]
raise SystemExit(asyncio.run(worker.main()))
'''.replace("METHOD", repr("aput" if pause in {"checkpoint", "final"} else "aput_writes")).replace("FINAL", repr(pause == "final"))
            command = [sys.executable, "-X", "utf8", "-B", "-c", code]
        else:
            command = [sys.executable, "-X", "utf8", "-B", "-m", "blm_ai_platform.workers.agent_worker",
                "--sandbox", "--once", "--lease-seconds", "3"]
        process = await asyncio.create_subprocess_exec(*command, env=environment,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        async def cleanup():
            if process.returncode is None:
                process.kill()
                await process.wait()
        self.addAsyncCleanup(cleanup)
        return process

    async def test_worker_process_executes_with_minimum_grants(self):
        process = await self.start_process()
        out, err = await asyncio.wait_for(process.communicate(), timeout=30)
        self.assertEqual(process.returncode, 0, (out.decode(), err.decode()))
        self.assertEqual(await self.scalar(sa.select(agent_run.c.status)), 3)
        self.assertEqual(await self.scalar(sa.select(sa.func.count()).select_from(step)), 2)
        async with self.worker_engine.begin() as db:
            for statement in (checkpoint.update().values(serializer_version=9), checkpoint.delete(),
                step.update().values(status=0), agent_event.delete(), agent_run.insert().values(id=3)):
                with self.assertRaises(sa.exc.DBAPIError) as caught:
                    await db.execute(statement)
                self.assertEqual(caught.exception.orig.args[0], 1142)

    async def test_in_process_graph_completes_with_restricted_worker(self):
        await execute(self.store, await self.store.claim("in-process-worker"))
        self.assertEqual(await self.scalar(sa.select(agent_run.c.status)), 3)

    async def interrupted_process(self, window):
        first = await self.start_process(window)
        line = await asyncio.wait_for(first.stdout.readline(), timeout=30)
        starts = []
        while line and line not in (b"READY\r\n", b"READY\n"):
            starts.append(json.loads(line))
            line = await asyncio.wait_for(first.stdout.readline(), timeout=30)
        if line != b"READY\r\n" and line != b"READY\n":
            out, err = await first.communicate()
            self.fail((line, out, err))
        first.kill()
        await asyncio.wait_for(first.wait(), timeout=10)
        self.assertEqual(await self.scalar(sa.select(sa.func.count()).select_from(step)), 2 if window == "final" else 1)
        # 真实等待租约到期；第二进程从数据库发现任务，不复用前进程内存。
        await asyncio.sleep(3.2)
        second = await self.start_process()
        out, err = await asyncio.wait_for(second.communicate(), timeout=30)
        self.assertEqual(second.returncode, 0, (out.decode(), err.decode()))
        self.assertTrue(any(item.get("node") == "facts" for item in starts))
        self.assertNotIn('"node": "facts"', out.decode())
        if window == "final":
            self.assertNotIn('"node": "summary"', out.decode())
        else:
            self.assertIn('"node": "summary"', out.decode())
        self.assertEqual(await self.scalar(sa.select(agent_run.c.status)), 3)
        self.assertEqual(await self.scalar(sa.select(agent_run.c.fence_token)), 2)
        async with self.root_engine.connect() as db:
            steps = (await db.execute(sa.select(step.c.node_key, step.c.fence_token).order_by(step.c.node_key))).all()
            events = (await db.execute(sa.select(agent_event.c.sequence).order_by(agent_event.c.sequence))).scalars().all()
        self.assertEqual(steps, [("facts", 1), ("summary", 1 if window == "final" else 2)])
        self.assertEqual(events, list(range(1, len(events) + 1)))

    async def test_killed_process_recovers_from_complete_checkpoint(self):
        await self.interrupted_process("checkpoint")

    async def test_killed_process_merges_pending_writes_without_repeating_completed_node(self):
        await self.interrupted_process("pending")

    async def test_killed_process_after_final_checkpoint_only_finishes_run(self):
        await self.interrupted_process("final")

    async def test_heartbeat_keeps_lease_while_checkpoint_is_delayed(self):
        saver_put = MySQLCheckpointSaver.aput
        delayed = False
        async def slow(saver, *args):
            nonlocal delayed
            if not delayed:
                delayed = True
                await asyncio.sleep(3.2)
            return await saver_put(saver, *args)
        lease = await self.store.claim("heartbeat-worker", lease_seconds=3)
        with patch.object(MySQLCheckpointSaver, "aput", slow):
            await execute(self.store, lease, lease_seconds=3)
        self.assertEqual(await self.scalar(sa.select(agent_run.c.status)), 3)
        self.assertEqual(await self.scalar(sa.select(agent_run.c.fence_token)), 1)

    async def test_checkpoint_and_event_rollback_together(self):
        saver = await self.saver()
        value = empty_checkpoint()
        with patch.object(self.store, "_event", side_effect=RuntimeError("synthetic event failure")), self.assertRaises(RuntimeError):
            await saver.aput(saver.config(), value, dict(source="input", step=-1), {})
        self.assertEqual(await self.scalar(sa.select(sa.func.count()).select_from(checkpoint)), 0)
        self.assertEqual(await self.scalar(sa.select(agent_run.c.event_sequence)), 2)

    async def test_pending_step_and_event_rollback_together_and_replay_is_idempotent(self):
        saver = await self.saver()
        config = await saver.aput(saver.config(), empty_checkpoint(), dict(source="input", step=-1), {})
        writes = [("facts", dict(input_length=4))]
        with patch.object(self.store, "_event", side_effect=RuntimeError("synthetic event failure")), self.assertRaises(RuntimeError):
            await saver.aput_writes(config, writes, "task-one")
        for table in (pending_write, step):
            self.assertEqual(await self.scalar(sa.select(sa.func.count()).select_from(table)), 0)
        await saver.aput_writes(config, writes, "task-one")
        sequence = await self.scalar(sa.select(agent_run.c.event_sequence))
        await saver.aput_writes(config, writes, "task-one")
        self.assertEqual(await self.scalar(sa.select(agent_run.c.event_sequence)), sequence)
        with self.assertRaises(AppError):
            await saver.aput_writes(config, [("facts", dict(input_length=5))], "task-one")
        self.assertEqual(await self.scalar(sa.select(sa.func.count()).select_from(step)), 1)

    async def test_old_worker_cannot_read_checkpoint_write_pending_or_checkpoint_after_takeover(self):
        saver = await self.saver()
        config = await saver.aput(saver.config(), empty_checkpoint(), dict(source="input", step=-1), {})
        await self.modify(agent_run.update().values(lease_until=sa.text("'1970-01-01 00:00:00'")))
        second = await self.store.claim("second-worker")
        for operation in (saver.aget_tuple(config), saver.aput_writes(config, [("facts", {})], "task-one"),
            saver.aput(config, empty_checkpoint(), dict(source="loop", step=0), {})):
            with self.assertRaises(AppError) as caught:
                await operation
            self.assertEqual(caught.exception.code, "agent_lease_lost")
        retained = await MySQLCheckpointSaver(self.store, second).aget_tuple(config)
        self.assertEqual(retained.checkpoint["id"], config["configurable"]["checkpoint_id"])
        await self.store.finish(second)

    async def test_unknown_serializer_pickle_and_cross_run_scope_are_rejected(self):
        saver = await self.saver()
        config = await saver.aput(saver.config(), empty_checkpoint(), dict(source="input", step=-1), {})
        for payload in (dict(v=2, kind="msgpack", data=""), dict(v=1, kind="pickle", data="")):
            with self.assertRaises(AppError):
                saver.decode(json.dumps(payload))
        with self.assertRaises(AppError):
            await saver.aget_tuple(dict(configurable=dict(thread_id="999")))
        await self.modify(checkpoint.update().values(serializer_version=9))
        with self.assertRaises(AppError) as caught:
            await saver.aget_tuple(config)
        self.assertEqual(caught.exception.code, "agent_checkpoint_format_invalid")

    async def test_schema_gate_precedes_claim(self):
        await self.modify(sa.text("UPDATE alembic_version SET version_num='20261228_0030'"))
        process = await self.start_process()
        out, _ = await asyncio.wait_for(process.communicate(), timeout=30)
        self.assertEqual(process.returncode, 1, out.decode())
        self.assertEqual(await self.scalar(sa.select(agent_run.c.status)), 1)
        self.assertEqual(await self.scalar(sa.select(agent_run.c.fence_token)), 0)

    async def http_sandbox(self):
        from blm_ai_platform.platform_gateway import agent_runs
        self.app.include_router(agent_runs.router)
        self.app.state.settings.agent_sandbox_enabled = True
        async with self.root_engine.begin() as db:
            row = (await db.execute(sa.select(agent_run))).mappings().one()
            await db.execute(sa.text(f"GRANT SELECT ON `{self.database}`.`od_agent_step` TO '{self.runtime_user}'@'localhost'"))
        self.identity.people[201].resource_access.append(dict(resource_type="agent",
            resource_id=str(row["agent_id"]), action="run", environment=1))
        return f"/agents/{row['agent_id']}/sandbox-runs", str(row["agent_version_id"])

    async def test_http_submission_worker_and_terminal_stream_form_one_loop(self):
        base, version = await self.http_sandbox()
        async with self.root_engine.begin() as db:
            for table in (agent_outbox, agent_event, agent_run):
                await db.execute(table.delete())
        created = self.accept(await self.request("POST", base, 201,
            dict(version_id=version, request_key="http-worker", request="HTTP合成输入")), 201)
        process = await self.start_process()
        out, err = await asyncio.wait_for(process.communicate(), timeout=30)
        self.assertEqual(process.returncode, 0, (out.decode(), err.decode()))
        result = self.accept(await self.request("GET", f"{base}/{created['id']}", 201))
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual([item["node"] for item in result["steps"]], ["facts", "summary"])
        self.assertEqual(result["steps"][1]["output"], dict(result=dict(sandbox=True, input_length=8)))
        streamed = await self.request("GET", f"{base}/{created['id']}/events", 201)
        self.assertIn('"status": "succeeded"', streamed.text)
        self.assertEqual(streamed.text.count("event: run.snapshot"), 1)

    async def test_worker_maintenance_closes_cancelled_and_expired_queued_tasks(self):
        base, version = await self.http_sandbox()
        self.accept(await self.request("POST", f"{base}/{self.run_id}/cancel", 201, {}))
        process = await self.start_process()
        out, err = await asyncio.wait_for(process.communicate(), timeout=30)
        self.assertEqual(process.returncode, 0, (out.decode(), err.decode()))
        self.assertEqual(self.accept(await self.request("GET", f"{base}/{self.run_id}", 201))["status"], "cancelled")
        created = self.accept(await self.request("POST", base, 201,
            dict(version_id=version, request_key="expired-worker", request="合成超时")), 201)
        await self.modify(agent_run.update().where(agent_run.c.id == int(created["id"])).values(
            deadline_at=sa.text("'1970-01-01 00:00:00'")))
        process = await self.start_process()
        out, err = await asyncio.wait_for(process.communicate(), timeout=30)
        self.assertEqual(process.returncode, 0, (out.decode(), err.decode()))
        result = self.accept(await self.request("GET", f"{base}/{created['id']}", 201))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["error_code"], "agent_run_timeout")
        self.assertEqual(await self.scalar(sa.select(sa.func.count()).select_from(step)), 0)
