"""正式只读Agent独立worker；固定图与网关委派，不加载用户代码"""

import argparse
import asyncio
from contextlib import suppress
import json
import secrets
import signal

import httpx
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker
from langgraph.graph import StateGraph, START, END

from blm_ai_platform.shared.clients import InternalServiceClient
from blm_ai_platform.shared.db.connection import create_mysql_engine
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.settings import load_settings
from blm_ai_platform.workers.agent_store import RunStore
from blm_ai_platform.workers.agent_worker import SandboxState, execute, require_runtime
from blm_ai_platform.workers.mysql_checkpoint import MySQLCheckpointSaver


def build_graph(saver, client, *, node_timeout, layer_timeout=None):
    async def cycle(state):
        result = await client.agent_request("platform-gateway", "/internal/v1/agents/cycle", "agent:execute",
            dict(run_id=saver.lease.run_id, lease_owner=saver.lease.owner, fence_token=saver.lease.fence_token,
                round=state.get("facts", {}).get("round", 0)), timeout=layer_timeout or node_timeout * 5 + 10)
        output = dict(facts=dict(round=result["round"], more=result["more"]))
        if not result["more"]:
            output["result"] = dict(answer=result["answer"])
        return output
    graph = StateGraph(SandboxState)
    graph.add_node("cycle", cycle)
    graph.add_edge(START, "cycle")
    graph.add_conditional_edges("cycle", lambda state: "cycle" if state["facts"]["more"] else END)
    return graph.compile(checkpointer=saver)


async def invoke(store, lease, client):
    from blm_ai_platform.platform_gateway.agent_models import agent_version
    saver = MySQLCheckpointSaver(store, lease)
    async with store.sessions.begin() as db:
        run, now = await store._owned(db, lease)
        artifact = await db.scalar(sa.select(agent_version.c.artifact).where(agent_version.c.id == run["agent_version_id"]))
        limits = artifact["limits"]
        remaining = (run["deadline_at"] - now).total_seconds()
    layers = artifact.get("coordination", {}).get("layers", [])
    saver.write_wait_seconds = limits["node_timeout_seconds"] * 5 + 10
    graph = build_graph(saver, client, node_timeout=limits["node_timeout_seconds"],
        layer_timeout=limits["run_timeout_seconds"] if layers else None)
    config = dict(**saver.config(), recursion_limit=max(len(layers), limits["max_model_calls"]) + 2)
    async with asyncio.timeout(remaining):
        previous = await saver.aget_tuple(config)
        await graph.ainvoke(None if previous else dict(request=run["input"]["request"]), config, durability="sync")
        result = await graph.aget_state(config)
        if result.next or "answer" not in result.values.get("result", {}):
            raise AppError(409, "agent_result_incomplete", "正式任务尚未保存完整结果")


async def main():
    parser = argparse.ArgumentParser(description="正式Agent独立执行worker")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    require_runtime()
    settings = load_settings("agent-worker")
    if not settings.agent_runtime_enabled:
        raise AppError(503, "agent_runtime_disabled", "正式Agent执行开关未启用")
    engine = create_mysql_engine(settings.mysql)
    stores = [RunStore(async_sessionmaker(engine, expire_on_commit=False), run_mode=mode) for mode in (1, 3)]
    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        with suppress(NotImplementedError):
            asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    owner = "agent_" + secrets.token_hex(12)
    try:
        async with httpx.AsyncClient(trust_env=False, follow_redirects=False) as http:
            client = InternalServiceClient(settings, http)
            async def runner(active_store, lease):
                await invoke(active_store, lease, client)
            while not stop.is_set():
                for store in stores:
                    await store.reconcile()
                    lease = await store.claim(owner)
                    if lease:
                        try:
                            await execute(store, lease, runner=runner)
                        except Exception as error:
                            print(json.dumps(dict(event="agent.execution.stopped", run_id=str(lease.run_id),
                                code=error.code if isinstance(error, AppError) else "agent_execution_failed")), flush=True)
                if args.once:
                    return
                try:
                    await asyncio.wait_for(stop.wait(), timeout=1)
                except TimeoutError:
                    pass
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
