"""固定事实、审批及沙箱操作流程；不调用模型、业务接口或生产权限服务"""

import asyncio
import json
import os
import sys
from typing import TypedDict

import sqlalchemy as sa
from sqlalchemy.dialects.mysql import insert
from langgraph.graph import StateGraph, START, END
from langgraph.types import Command, interrupt

from database import action, audit, receipt, engine, identifier
from mysql_saver import MySQLSaver, digest


class State(TypedDict, total=False):
    request_key: str
    proposal_hash: str
    facts: bool
    approved: bool
    result: str
    left: bool
    right: bool


async def record(database, thread, node):
    async with database.begin() as db:
        await db.execute(audit.insert().values(id=identifier(), thread_key=thread, node_key=node))


def build(database, *, parallel=False):
    async def facts(state):
        await record(database, state["request_key"], "facts")
        return {"facts": True}

    async def approval(state):
        decision = interrupt({"proposal_hash": state["proposal_hash"], "operation": "sandbox-photo"})
        return {"approved": decision.get("approved") is True
                and decision.get("proposal_hash") == state["proposal_hash"]}

    async def execute(state, config):
        # 此处策略仅为原型夹具；正式引擎必须重新查询平台权限、业务身份和有效期
        if not state.get("approved"):
            return {"result": "DENIED"}
        key = state["request_key"]
        async with database.begin() as db:
            row = (await db.execute(sa.select(action).where(action.c.request_key == key).with_for_update())).mappings().first()
            if row is None:
                if config["configurable"].get("policy", "allowed") != "allowed":
                    return {"result": "DENIED"}
                await db.execute(action.insert().values(id=identifier(), request_key=key, status=1))
            elif row["status"] == 2:
                return {"result": "SUCCEEDED"}
            else:
                await db.execute(action.update().where(action.c.request_key == key).values(status=3))
        if row is not None:
            # 旧执行者可能已发请求；只查询回执，绝不再次发送
            interrupt({"status": "RECONCILING", "request_key": key})
            while True:
                async with database.connect() as db:
                    known = await db.scalar(sa.select(receipt.c.result).where(receipt.c.request_key == key))
                if known:
                    break
                interrupt({"status": "RECONCILING", "reason": "NO_RECEIPT"})
        else:
            if os.environ.get("BLM_M0_FAULT") == "before-send":
                os._exit(74)
            await record(database, key, "sandbox-send")
            async with database.begin() as db:
                statement = insert(receipt).values(id=identifier(), request_key=key, result="PHOTO_REQUESTED")
                await db.execute(statement.on_duplicate_key_update(id=receipt.c.id))
            if os.environ.get("BLM_M0_FAULT") == "after-receipt":
                os._exit(73)
        async with database.begin() as db:
            await db.execute(action.update().where(action.c.request_key == key).values(status=2))
        return {"result": "SUCCEEDED"}

    async def left(state):
        await record(database, state["request_key"], "left")
        return {"left": True}

    async def right(state):
        if os.environ.get("BLM_M0_FAULT") == "pending":
            await asyncio.sleep(60)
        await record(database, state["request_key"], "right")
        return {"right": True}

    graph = StateGraph(State)
    if parallel:
        graph.add_node("left_node", left)
        graph.add_node("right_node", right)
        graph.add_edge(START, "left_node")
        graph.add_edge(START, "right_node")
        graph.add_edge("left_node", END)
        graph.add_edge("right_node", END)
    else:
        graph.add_node("facts_node", facts)
        graph.add_node("approval_node", approval)
        graph.add_node("execute_node", execute)
        graph.add_edge(START, "facts_node")
        graph.add_edge("facts_node", "approval_node")
        graph.add_edge("approval_node", "execute_node")
        graph.add_edge("execute_node", END)
    return graph.compile(checkpointer=MySQLSaver(database))


async def main():
    thread, operation = sys.argv[1:3]
    database = engine()
    try:
        graph = build(database, parallel=operation.startswith("parallel"))
        config = {"configurable": {"thread_id": thread, "policy": os.environ.get("BLM_M0_POLICY", "allowed")},
                  "recursion_limit": 20}
        proposal = digest(thread, "sandbox-photo")
        if operation in ("start", "parallel-start"):
            value = {"request_key": thread, "proposal_hash": proposal}
        elif operation == "approve":
            value = Command(resume={"approved": True, "proposal_hash": proposal})
        elif operation == "reject":
            value = Command(resume={"approved": False, "proposal_hash": proposal})
        elif operation == "changed-proposal":
            value = Command(resume={"approved": True, "proposal_hash": "changed"})
        elif operation == "reconcile":
            value = Command(resume={"reconcile": True})
        elif operation in ("resume", "parallel-resume"):
            value = None
        else:
            raise ValueError("未知原型操作")
        await graph.ainvoke(value, config, durability="sync")
        snapshot = await graph.aget_state(config)
        print(json.dumps({"values": snapshot.values, "next": snapshot.next,
                          "interrupts": [item.value for task in snapshot.tasks for item in task.interrupts]},
                         ensure_ascii=False))
    finally:
        await database.dispose()


if __name__ == "__main__":
    asyncio.run(main())
