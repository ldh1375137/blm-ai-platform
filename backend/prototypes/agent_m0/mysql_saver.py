"""M0 异步 MySQL saver；仅验证普通状态通道，不提供生产租约或事件原子提交"""

import base64
import hashlib
import json
import os

import sqlalchemy as sa
from sqlalchemy.dialects.mysql import insert
from langgraph.checkpoint.base import (
    BaseCheckpointSaver, CheckpointTuple, WRITES_IDX_MAP, get_checkpoint_metadata, writes_sort_key,
)
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from database import checkpoint, pending_write, identifier


def digest(*values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def config_for(thread, namespace, key):
    return {"configurable": {"thread_id": thread, "checkpoint_ns": namespace, "checkpoint_id": key}}


class MySQLSaver(BaseCheckpointSaver[int]):
    """固定序列化封套版本，检查点与一批 pending writes 分别以事务提交"""

    def __init__(self, database):
        super().__init__(serde=JsonPlusSerializer(pickle_fallback=False))
        self.database = database

    def encode(self, value):
        kind, data = self.serde.dumps_typed(value)
        return json.dumps({"v": 1, "kind": kind, "data": base64.b64encode(data).decode("ascii")})

    def decode(self, payload):
        value = json.loads(payload)
        if value["v"] != 1:
            raise ValueError("不支持的原型序列化版本")
        return self.serde.loads_typed((value["kind"], base64.b64decode(value["data"], validate=True)))

    async def aget_tuple(self, config):
        scope = config["configurable"]
        thread, namespace = scope["thread_id"], scope.get("checkpoint_ns", "")
        query = sa.select(checkpoint).where(checkpoint.c.scope_hash == digest(thread, namespace))
        if key := scope.get("checkpoint_id"):
            query = query.where(checkpoint.c.identity_hash == digest(thread, namespace, key))
        async with self.database.connect() as db:
            row = (await db.execute(query.order_by(checkpoint.c.checkpoint_key.desc()).limit(1))).mappings().first()
            if row is None:
                return None
            writes = (await db.execute(sa.select(pending_write).where(
                pending_write.c.checkpoint_hash == row["identity_hash"]
            ))).mappings().all()
        writes = sorted(writes, key=lambda w: writes_sort_key(w["task_path"], w["task_key"], w["write_index"]))
        return CheckpointTuple(
            config=config_for(thread, namespace, row["checkpoint_key"]),
            checkpoint=self.decode(row["payload"]), metadata=self.decode(row["metadata_payload"]),
            parent_config=config_for(thread, namespace, row["parent_key"]) if row["parent_key"] else None,
            pending_writes=[(w["task_key"], w["channel"], self.decode(w["payload"])) for w in writes],
        )

    async def aput(self, config, value, metadata, new_versions):
        scope = config["configurable"]
        thread, namespace = scope["thread_id"], scope.get("checkpoint_ns", "")
        statement = insert(checkpoint).values(
            id=identifier(), thread_key=thread, namespace=namespace, checkpoint_key=value["id"],
            scope_hash=digest(thread, namespace),
            parent_key=scope.get("checkpoint_id", ""), identity_hash=digest(thread, namespace, value["id"]),
            payload=self.encode(value), metadata_payload=self.encode(get_checkpoint_metadata(config, metadata)),
        )
        async with self.database.begin() as db:
            # 检查点标识不可变，重复提交不覆盖已保存的状态
            await db.execute(statement.on_duplicate_key_update(id=checkpoint.c.id))
        if os.environ.get("BLM_M0_FAULT") == "checkpoint" and value["channel_values"].get("facts"):
            os._exit(71)
        return config_for(thread, namespace, value["id"])

    async def aput_writes(self, config, writes, task_id, task_path=""):
        scope = config["configurable"]
        key = digest(scope["thread_id"], scope.get("checkpoint_ns", ""), scope["checkpoint_id"])
        async with self.database.begin() as db:
            for index, (channel, value) in enumerate(writes):
                index = WRITES_IDX_MAP.get(channel, index)
                statement = insert(pending_write).values(
                    id=identifier(), checkpoint_hash=key, identity_hash=digest(key, task_id, index),
                    task_key=task_id, task_path=task_path, write_index=index, channel=channel,
                    payload=self.encode(value),
                )
                updates = {"payload": statement.inserted.payload} if index < 0 else {"id": pending_write.c.id}
                await db.execute(statement.on_duplicate_key_update(**updates))
        if os.environ.get("BLM_M0_FAULT") == "pending" and any(c == "left" for c, _ in writes):
            os._exit(72)

    async def alist(self, config, *, filter=None, before=None, limit=None):
        scope = config["configurable"]
        query = sa.select(checkpoint.c.checkpoint_key).where(
            checkpoint.c.scope_hash == digest(scope["thread_id"], scope.get("checkpoint_ns", "")),
        ).order_by(checkpoint.c.checkpoint_key.desc())
        if before:
            query = query.where(checkpoint.c.checkpoint_key < before["configurable"]["checkpoint_id"])
        async with self.database.connect() as db:
            keys = (await db.execute(query)).scalars().all()
        count = 0
        for key in keys:
            if limit is not None and count >= limit:
                break
            item = await self.aget_tuple(config_for(scope["thread_id"], scope.get("checkpoint_ns", ""), key))
            if filter and not all(item.metadata.get(k) == v for k, v in filter.items()):
                continue
            count += 1
            yield item
