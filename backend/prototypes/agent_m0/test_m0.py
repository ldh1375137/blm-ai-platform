"""本机真实 MySQL 与独立进程恢复用例，不连接模型或业务系统"""

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy.exc import DBAPIError
from langgraph.checkpoint.base import empty_checkpoint

from database import action, audit, checkpoint, pending_write, receipt, engine
from mysql_saver import MySQLSaver, config_for


class RecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.database = engine()
        self.thread = uuid4().hex

    async def asyncTearDown(self):
        await self.database.dispose()

    def child(self, operation, *, fault="", policy="allowed", code=0):
        process = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(Path(__file__).with_name("workflow.py")),
             self.thread, operation],
            env={**os.environ, "BLM_M0_FAULT": fault, "BLM_M0_POLICY": policy},
            capture_output=True, text=True, encoding="utf-8", timeout=25,
        )
        self.assertEqual(process.returncode, code, process.stderr)
        return json.loads(process.stdout) if code == 0 else None

    async def count(self, target, **conditions):
        query = sa.select(sa.func.count()).select_from(target)
        for key, value in conditions.items():
            query = query.where(target.c[key] == value)
        async with self.database.connect() as db:
            return await db.scalar(query)

    async def test_checkpoint_survives_hard_process_exit(self):
        self.child("start", fault="checkpoint", code=71)
        self.assertGreater(await self.count(checkpoint, thread_key=self.thread), 0)
        result = self.child("resume")
        self.assertTrue(result["values"]["facts"])
        self.assertTrue(result["interrupts"])
        self.assertEqual(await self.count(audit, thread_key=self.thread, node_key="facts"), 1)

    async def test_pending_writes_skip_completed_parallel_node(self):
        self.child("parallel-start", fault="pending", code=72)
        saver = MySQLSaver(self.database)
        saved = await saver.aget_tuple({"configurable": {"thread_id": self.thread}})
        self.assertTrue(any(channel == "left" for _, channel, _ in saved.pending_writes))
        result = self.child("parallel-resume")
        self.assertTrue(result["values"]["left"])
        self.assertTrue(result["values"]["right"])
        self.assertEqual(await self.count(audit, thread_key=self.thread, node_key="left"), 1)
        self.assertEqual(await self.count(audit, thread_key=self.thread, node_key="right"), 1)

    async def test_approval_resumes_in_another_process(self):
        waiting = self.child("start")
        self.assertTrue(waiting["interrupts"])
        self.assertEqual(await self.count(receipt, request_key=self.thread), 0)
        completed = self.child("approve")
        self.assertEqual(completed["values"]["result"], "SUCCEEDED")
        self.assertEqual(completed["next"], [])
        self.assertEqual(await self.count(receipt, request_key=self.thread), 1)

    async def test_rejection_never_sends(self):
        self.child("start")
        self.assertEqual(self.child("reject")["values"]["result"], "DENIED")
        self.assertEqual(await self.count(action, request_key=self.thread), 0)

    async def test_changed_proposal_never_sends(self):
        self.child("start")
        self.assertEqual(self.child("changed-proposal")["values"]["result"], "DENIED")
        self.assertEqual(await self.count(receipt, request_key=self.thread), 0)

    async def test_revoked_policy_is_rechecked_after_approval(self):
        self.child("start")
        self.assertEqual(self.child("approve", policy="revoked")["values"]["result"], "DENIED")
        self.assertEqual(await self.count(action, request_key=self.thread), 0)

    async def test_expired_policy_is_rechecked_after_approval(self):
        self.child("start")
        self.assertEqual(self.child("approve", policy="expired")["values"]["result"], "DENIED")
        self.assertEqual(await self.count(action, request_key=self.thread), 0)

    async def test_lost_receipt_reconciles_without_resending(self):
        self.child("start")
        self.child("approve", fault="after-receipt", code=73)
        self.assertEqual(await self.count(receipt, request_key=self.thread), 1)
        recovering = self.child("resume")
        self.assertEqual(recovering["interrupts"][0]["status"], "RECONCILING")
        self.assertEqual(await self.count(action, request_key=self.thread, status=3), 1)
        completed = self.child("reconcile")
        self.assertEqual(completed["values"]["result"], "SUCCEEDED")
        self.assertEqual(await self.count(audit, thread_key=self.thread, node_key="sandbox-send"), 1)

    async def test_unknown_unsent_request_remains_waiting(self):
        self.child("start")
        self.child("approve", fault="before-send", code=74)
        self.assertTrue(self.child("resume")["interrupts"])
        waiting = self.child("reconcile")
        self.assertEqual(waiting["interrupts"][0]["reason"], "NO_RECEIPT")
        self.assertEqual(await self.count(receipt, request_key=self.thread), 0)
        self.assertEqual(await self.count(audit, thread_key=self.thread, node_key="sandbox-send"), 0)

    async def test_revocation_does_not_hide_a_previous_unknown_write(self):
        self.child("start")
        self.child("approve", fault="after-receipt", code=73)
        waiting = self.child("resume", policy="revoked")
        self.assertEqual(waiting["interrupts"][0]["status"], "RECONCILING")
        completed = self.child("reconcile", policy="revoked")
        self.assertEqual(completed["values"]["result"], "SUCCEEDED")
        self.assertEqual(await self.count(audit, thread_key=self.thread, node_key="sandbox-send"), 1)

    async def test_serialization_and_namespaces_survive_new_saver(self):
        original = empty_checkpoint()
        original["channel_values"] = {"value": {"time": datetime(2026, 12, 28, tzinfo=UTC),
                                                 "amount": Decimal("1.234567"), "bytes": b"m0", "text": "恢复"}}
        saver = MySQLSaver(self.database)
        config = await saver.aput(config_for(self.thread, "child", ""), original, {"source": "input", "step": 0}, {})
        restored = await MySQLSaver(self.database).aget_tuple(config)
        self.assertEqual(restored.checkpoint, original)
        self.assertIsNone(await saver.aget_tuple(config_for(self.thread, "", original["id"])))
        self.assertIsNone(await saver.aget_tuple(config_for("other-" + self.thread, "child", original["id"])))
        self.assertIsNone(await saver.aget_tuple(config_for(self.thread, "CHILD", original["id"])))

    async def test_pending_write_replay_and_special_channel_update(self):
        saver = MySQLSaver(self.database)
        config = await saver.aput(config_for(self.thread, "", ""), empty_checkpoint(), {"source": "input"}, {})
        await saver.aput_writes(config, [("value", 1)], "task-b", "b")
        await saver.aput_writes(config, [("value", 99)], "task-b", "b")
        await saver.aput_writes(config, [("__error__", "old")], "task-a", "a")
        await saver.aput_writes(config, [("__error__", "new")], "task-a", "a")
        loaded = await saver.aget_tuple(config)
        self.assertEqual(loaded.pending_writes, [("task-a", "__error__", "new"), ("task-b", "value", 1)])

    async def test_checkpoint_history_filter_and_parent(self):
        saver = MySQLSaver(self.database)
        first = await saver.aput(config_for(self.thread, "", ""), empty_checkpoint(), {"step": 0}, {})
        second = await saver.aput(first, empty_checkpoint(), {"step": 1}, {})
        current = await saver.aget_tuple(second)
        self.assertEqual(current.parent_config, first)
        history = [item async for item in saver.alist(second, filter={"step": 0}, limit=1)]
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0].config, first)

    async def test_unknown_serializer_version_fails_closed(self):
        saver = MySQLSaver(self.database)
        with self.assertRaisesRegex(ValueError, "序列化版本"):
            saver.decode('{"v":2}')

    async def test_runner_cannot_access_platform_database_or_create_tables(self):
        with self.assertRaises(DBAPIError):
            async with self.database.connect() as db:
                await db.execute(sa.text("SELECT version_num FROM blm_ai_platform.alembic_version"))
        with self.assertRaises(DBAPIError):
            async with self.database.begin() as db:
                await db.execute(sa.text("CREATE TABLE od_m0_forbidden (id INT)"))


if __name__ == "__main__":
    unittest.main()
