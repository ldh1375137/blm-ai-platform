"""独立沙箱 worker；固定两节点图，不执行候选中的模型、工具或任务说明。"""

import argparse
import asyncio
from contextlib import suppress
from importlib.metadata import version
import json
import os
import secrets
import signal
from typing import TypedDict

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker
from langgraph.graph import END, START, StateGraph

from blm_ai_platform.platform_gateway.agent_models import agent_version
from blm_ai_platform.platform_gateway.agents import canonical_hash
from blm_ai_platform.platform_gateway.agent_schemas import AgentDraft
from blm_ai_platform.shared.db.schema import BUSINESS_TOOL_CONFIG_REVISIONS
from blm_ai_platform.shared.db.connection import create_mysql_engine
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.settings import MySQLSettings
from blm_ai_platform.workers.agent_store import RunStore, clock
from blm_ai_platform.workers.mysql_checkpoint import MySQLCheckpointSaver


class SandboxState(TypedDict, total=False):
    request: str
    facts: dict
    result: dict


def require_runtime():
    if version("langgraph") != "1.3.6" or version("langgraph-checkpoint") != "4.4.2":
        raise AppError(503, "agent_runtime_version_invalid", "worker须使用锁定的LangGraph运行时")
    # 固定沙箱禁用外部追踪，不向模型厂商或LangSmith发送运行内容。
    os.environ["LANGSMITH_TRACING"] = "false"
    os.environ["LANGCHAIN_TRACING_V2"] = "false"


def build_graph(saver, node_timeout):
    async def facts(state):
        return dict(facts=dict(input_length=len(state["request"])))

    async def summary(state):
        return dict(result=dict(sandbox=True, input_length=state["facts"]["input_length"]))

    def bounded(node):
        async def call(state):
            print(json.dumps(dict(event="sandbox.node.started", run_id=str(saver.lease.run_id),
                node=node.__name__, fence_token=saver.lease.fence_token)), flush=True)
            async with asyncio.timeout(node_timeout):
                return await node(state)
        return call

    graph = StateGraph(SandboxState)
    graph.add_node("facts_node", bounded(facts))
    graph.add_node("summary_node", bounded(summary))
    graph.add_edge(START, "facts_node")
    graph.add_edge("facts_node", "summary_node")
    graph.add_edge("summary_node", END)
    return graph.compile(checkpointer=saver)


async def invoke(store, lease):
    saver = MySQLCheckpointSaver(store, lease)
    async with store.sessions.begin() as db:
        run, _ = await saver.owned(db)
        candidate = (await db.execute(sa.select(agent_version).where(agent_version.c.id == run["agent_version_id"],
            agent_version.c.agent_id == run["agent_id"], agent_version.c.tenant_id == 0,
            agent_version.c.is_deleted == 0))).mappings().one_or_none()
        if (not candidate or candidate["schema_version"] != 1 or candidate["artifact_hash"] != run["artifact_hash"]
            or canonical_hash(candidate["artifact"]) != run["artifact_hash"]
            or candidate["artifact"].get("graph", {}).get("template") != "readonly-tools-v1"
            or candidate["artifact"].get("graph", {}).get("writes_enabled") is not False):
            raise AppError(409, "agent_artifact_invalid", "任务固定的候选产物无效")
        limits = AgentDraft(limits=candidate["artifact"]["limits"]).limits
        remaining = (run["deadline_at"] - await clock(db)).total_seconds()
        if not limits.node_timeout_seconds:
            raise AppError(409, "agent_limits_missing", "候选缺少节点时限")
    saver.write_wait_seconds = limits.node_timeout_seconds
    graph = build_graph(saver, limits.node_timeout_seconds)
    config = dict(**saver.config(), recursion_limit=8)
    async with asyncio.timeout(remaining):
        previous = await saver.aget_tuple(config)
        # 空任务才传初始输入；恢复必须传None，否则会重新建立输入超步。
        value = None if previous else dict(request=run["input"]["request"])
        await graph.ainvoke(value, config, durability="sync")
        snapshot = await graph.aget_state(config)
        if snapshot.next or not snapshot.values.get("result", {}).get("sandbox"):
            raise AppError(409, "agent_sandbox_incomplete", "沙箱图尚未形成完整结果")


async def execute(store, lease, *, lease_seconds=30, runner=invoke):
    async def heartbeat():
        while True:
            await asyncio.sleep(lease_seconds / 3)
            await store.renew(lease, lease_seconds=lease_seconds)

    work = asyncio.create_task(runner(store, lease))
    renewal = asyncio.create_task(heartbeat())
    try:
        done, _ = await asyncio.wait({work, renewal}, return_when=asyncio.FIRST_COMPLETED)
        if renewal in done:
            await renewal
        await work
        await store.finish(lease)
    except AppError as error:
        if error.code != "agent_lease_lost":
            with suppress(AppError):
                await store.finish(lease, error_code=error.code)
        raise
    except Exception:
        with suppress(AppError):
            await store.finish(lease, error_code="agent_sandbox_execution_failed")
        raise
    finally:
        work.cancel()
        renewal.cancel()
        await asyncio.gather(work, renewal, return_exceptions=True)


async def main():
    parser = argparse.ArgumentParser(description="Agent隔离沙箱worker，无模型或业务执行能力")
    parser.add_argument("--sandbox", required=True, action="store_true")
    parser.add_argument("--once", action="store_true", help="处理一个可认领任务后退出")
    parser.add_argument("--lease-seconds", type=int, default=30, choices=range(3, 301), metavar="3..300")
    args = parser.parse_args()
    require_runtime()
    settings = MySQLSettings.model_validate_json(os.environ["BLM_AGENT_WORKER_MYSQL"])
    engine = create_mysql_engine(settings)
    store = RunStore(async_sessionmaker(engine, expire_on_commit=False))
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for name in (signal.SIGTERM, signal.SIGINT):
        with suppress(NotImplementedError):
            loop.add_signal_handler(name, stop.set)
    owner = "sandbox_" + secrets.token_hex(12)
    try:
        # 在认领前核对新结构，避免旧库任务被错误标记为执行失败。
        async with store.sessions() as db:
            if await db.scalar(sa.text("SELECT version_num FROM alembic_version")) not in {"20261228_0031", "20261228_0032", "20261229_0033", "20261230_0034", *BUSINESS_TOOL_CONFIG_REVISIONS}:
                raise AppError(503, "agent_checkpoint_migration_required", "检查点需先完成0031迁移")
        while not stop.is_set():
            await store.reconcile()
            lease = await store.claim(owner, lease_seconds=args.lease_seconds)
            if lease:
                try:
                    await execute(store, lease, lease_seconds=args.lease_seconds)
                    print(json.dumps(dict(event="sandbox.completed", run_id=str(lease.run_id))), flush=True)
                except Exception as error:
                    print(json.dumps(dict(event="sandbox.failed", run_id=str(lease.run_id),
                        code=error.code if isinstance(error, AppError) else "agent_sandbox_execution_failed")), flush=True)
                    if args.once:
                        await store.reconcile()
                        return 1
                await store.reconcile()
            if args.once:
                return 0
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=1)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except Exception as error:
        print(json.dumps(dict(event="sandbox.worker_stopped",
            code=error.code if isinstance(error, AppError) else "agent_worker_configuration_failed")), flush=True)
        raise SystemExit(1)
