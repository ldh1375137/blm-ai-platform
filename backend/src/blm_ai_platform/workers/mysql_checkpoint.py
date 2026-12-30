"""固定沙箱图的异步 saver；所有读写均复核任务租约，不支持子图或任意反序列化。"""

import asyncio
import base64
import json
import re

import sqlalchemy as sa
from langgraph.checkpoint.base import BaseCheckpointSaver, CheckpointTuple, WRITES_IDX_MAP, get_checkpoint_metadata, writes_sort_key
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from blm_ai_platform.platform_gateway.agents import canonical_hash
from blm_ai_platform.shared.db.schema import BUSINESS_TOOL_CONFIG_REVISIONS
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.workers.agent_store import identifier
from blm_ai_platform.workers.checkpoint_models import checkpoint, pending_write, step


class MySQLCheckpointSaver(BaseCheckpointSaver[int]):
    def __init__(self, store, lease):
        super().__init__(serde=JsonPlusSerializer(pickle_fallback=False,
            allowed_json_modules=[], allowed_msgpack_modules=[]))
        self.store, self.lease = store, lease
        self.write_wait_seconds = 30

    def config(self, key=None):
        scope = dict(thread_id=str(self.lease.run_id), checkpoint_ns="")
        if key:
            scope["checkpoint_id"] = key
        return dict(configurable=scope)

    def scope(self, config):
        scope = config["configurable"]
        key = scope.get("checkpoint_id", "")
        if (scope.get("thread_id") != str(self.lease.run_id) or scope.get("checkpoint_ns", "")
            or not isinstance(key, str) or key and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", key)):
            raise AppError(409, "agent_checkpoint_scope_invalid", "检查点不属于当前沙箱任务")
        return key

    def encode(self, value):
        kind, data = self.serde.dumps_typed(value)
        return json.dumps(dict(v=1, kind=kind, data=base64.b64encode(data).decode("ascii")), separators=(",", ":"))

    def decode(self, payload):
        value = json.loads(payload)
        if value.get("v") != 1 or value.get("kind") not in {"json", "msgpack", "bytes", "null"}:
            raise AppError(409, "agent_checkpoint_format_invalid", "不支持的检查点序列化版本")
        return self.serde.loads_typed((value["kind"], base64.b64decode(value["data"], validate=True)))

    async def owned(self, db):
        if await db.scalar(sa.text("SELECT version_num FROM alembic_version")) not in {"20261228_0031", "20261228_0032", "20261229_0033", "20261230_0034", *BUSINESS_TOOL_CONFIG_REVISIONS}:
            raise AppError(503, "agent_checkpoint_migration_required", "检查点需先完成0031迁移")
        return await self.store._owned(db, self.lease)

    def query(self, key=""):
        query = sa.select(checkpoint).where(checkpoint.c.tenant_id == 0,
            checkpoint.c.run_id == self.lease.run_id)
        return query.where(checkpoint.c.checkpoint_key == key) if key else query

    async def wait_for_parent(self, key, node=""):
        # LangGraph异步调度checkpoint与pending writes，两者可以先后进入saver。
        # 每次短事务后释放任务锁，避免等待方挡住待完成的提交。
        try:
            async with asyncio.timeout(self.write_wait_seconds):
                while True:
                    async with self.store.sessions.begin() as db:
                        await self.owned(db)
                        parent = (await db.execute(self.query(key))).mappings().one_or_none()
                        if parent and (not node or await db.scalar(sa.select(step.c.id).where(
                            step.c.run_id == self.lease.run_id, step.c.tenant_id == 0,
                            step.c.checkpoint_seq == parent["checkpoint_seq"], step.c.node_key == node))):
                            return
                    await asyncio.sleep(0.01)
        except TimeoutError:
            raise AppError(409, "agent_checkpoint_order_timeout", "检查点或节点结果未在节点时限内提交") from None

    async def aget_tuple(self, config):
        key = self.scope(config)
        async with self.store.sessions.begin() as db:
            await self.owned(db)
            row = (await db.execute(self.query(key).order_by(checkpoint.c.checkpoint_seq.desc()).limit(1))).mappings().first()
            if row is None:
                return None
            if row["serializer_version"] != 1:
                raise AppError(409, "agent_checkpoint_format_invalid", "不支持的检查点序列化版本")
            writes = (await db.execute(sa.select(pending_write).where(pending_write.c.tenant_id == 0,
                pending_write.c.run_id == self.lease.run_id,
                pending_write.c.checkpoint_seq == row["checkpoint_seq"]))).mappings().all()
        writes = sorted(writes, key=lambda item: writes_sort_key(item["task_path"], item["task_key"], item["write_index"]))
        return CheckpointTuple(config=self.config(row["checkpoint_key"]), checkpoint=self.decode(row["state"]),
            metadata=self.decode(row["metadata_payload"]),
            parent_config=self.config(row["parent_key"]) if row["parent_key"] else None,
            pending_writes=[(item["task_key"], item["channel"], self.decode(item["value"])) for item in writes])

    async def aput(self, config, value, metadata, new_versions):
        parent_key = self.scope(config)
        key = value["id"]
        self.scope(self.config(key))
        state, details = self.encode(value), self.encode(get_checkpoint_metadata(config, metadata))
        # 固定两节点沙箱：推进完整状态前，先保证该节点结果及步骤事件已持久化。
        node = {1: "facts", 2: "summary"}.get(metadata.get("step")) if metadata.get("source") == "loop" else None
        if self.store.run_mode != 2:
            node = "cycle" if metadata.get("source") == "loop" and metadata.get("step", 0) > 0 else None
        if node and parent_key:
            await self.wait_for_parent(parent_key, node)
        async with self.store.sessions.begin() as db:
            run, _ = await self.owned(db)
            existing = (await db.execute(self.query(key))).mappings().one_or_none()
            if existing:
                if existing["state"] != state or existing["metadata_payload"] != details or existing["parent_key"] != parent_key:
                    raise AppError(409, "agent_checkpoint_conflict", "同一检查点不可替换内容")
                return self.config(key)
            parent = (await db.execute(self.query(parent_key))).mappings().one_or_none() if parent_key else None
            latest = await db.scalar(sa.select(sa.func.max(checkpoint.c.checkpoint_seq)).where(
                checkpoint.c.run_id == self.lease.run_id, checkpoint.c.tenant_id == 0)) or 0
            if (parent_key and not parent) or (latest and (not parent or parent["checkpoint_seq"] != latest)):
                raise AppError(409, "agent_checkpoint_parent_invalid", "沙箱检查点必须延续最新状态")
            sequence = latest + 1
            await db.execute(checkpoint.insert().values(id=identifier(), run_id=self.lease.run_id,
                checkpoint_seq=sequence, parent_seq=parent["checkpoint_seq"] if parent else 0,
                checkpoint_key=key, parent_key=parent_key, fence_token=self.lease.fence_token,
                serializer_version=1, state=state, metadata_payload=details))
            await self.store._event(db, run, "checkpoint.saved", dict(checkpoint_seq=sequence))
        return self.config(key)

    async def aput_writes(self, config, writes, task_id, task_path=""):
        key = self.scope(config)
        if (not isinstance(task_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", task_id)
            or len(task_path) > 300 or any(not isinstance(channel, str) or len(channel) > 300 for channel, _ in writes)):
            raise AppError(409, "agent_checkpoint_write_invalid", "沙箱状态写入标识无效")
        if not key:
            raise AppError(409, "agent_checkpoint_parent_invalid", "状态写入缺少检查点标识")
        await self.wait_for_parent(key)
        async with self.store.sessions.begin() as db:
            run, _ = await self.owned(db)
            parent = (await db.execute(self.query(key))).mappings().one_or_none() if key else None
            if not parent:
                raise AppError(409, "agent_checkpoint_parent_invalid", "状态写入缺少已保存的检查点")
            for position, (channel, value) in enumerate(writes):
                index = WRITES_IDX_MAP.get(channel, position)
                identity = canonical_hash([parent["checkpoint_seq"], task_id, index])
                query = sa.select(pending_write).where(pending_write.c.tenant_id == 0,
                    pending_write.c.run_id == self.lease.run_id, pending_write.c.identity_hash == identity)
                existing = (await db.execute(query)).mappings().one_or_none()
                payload = self.encode(value)
                values = dict(channel=channel, value=payload, task_path=task_path, fence_token=self.lease.fence_token)
                if existing and index < 0:
                    await db.execute(pending_write.update().where(pending_write.c.id == existing["id"]).values(**values))
                elif existing:
                    if any(existing[name] != values[name] for name in ("channel", "value", "task_path")):
                        raise AppError(409, "agent_pending_write_conflict", "已保存的普通状态写入不可变")
                else:
                    await db.execute(pending_write.insert().values(id=identifier(), run_id=self.lease.run_id,
                        checkpoint_seq=parent["checkpoint_seq"], identity_hash=identity,
                        task_key=task_id, write_index=index, **values))
            output = {channel: value for channel, value in writes if channel in {"facts", "result"}}
            if output:
                existing_step = (await db.execute(sa.select(step).where(step.c.tenant_id == 0,
                    step.c.run_id == self.lease.run_id, step.c.task_key == task_id))).mappings().one_or_none()
                node = "facts" if "facts" in output else "summary"
                if self.store.run_mode != 2:
                    node = "cycle"
                if existing_step and existing_step["output"] != output:
                    raise AppError(409, "agent_step_conflict", "已完成步骤不可替换结果")
                if not existing_step:
                    await db.execute(step.insert().values(id=identifier(), run_id=self.lease.run_id,
                        checkpoint_seq=parent["checkpoint_seq"], task_key=task_id, node_key=node,
                        status=1, fence_token=self.lease.fence_token, output=output))
                    await self.store._event(db, run, "step.completed", dict(node=node, checkpoint_seq=parent["checkpoint_seq"]))

    async def alist(self, config, *, filter=None, before=None, limit=None):
        # 仅供固定沙箱的状态历史查询，不支持跨任务或子图。
        self.scope(config)
        async with self.store.sessions.begin() as db:
            await self.owned(db)
            query = self.query()
            if before:
                key = self.scope(before)
                parent = (await db.execute(self.query(key))).mappings().one()
                query = query.where(checkpoint.c.checkpoint_seq < parent["checkpoint_seq"])
            keys = (await db.execute(query.order_by(checkpoint.c.checkpoint_seq.desc()))).mappings().all()
        count = 0
        for row in keys:
            if limit is not None and count >= limit:
                break
            item = await self.aget_tuple(self.config(row["checkpoint_key"]))
            if filter and not all(item.metadata.get(name) == value for name, value in filter.items()):
                continue
            count += 1
            yield item
