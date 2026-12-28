"""平台网关的独立 ASGI 应用入口"""

from contextlib import asynccontextmanager
import asyncio
import logging
from types import SimpleNamespace

import httpx
import anyio

from blm_ai_platform.platform_gateway.model_client import ModelClient
from blm_ai_platform.platform_gateway.routes import router
from blm_ai_platform.platform_gateway.access import router as access_router
from blm_ai_platform.platform_gateway.invocation import router as invocation_router, compat_router
from blm_ai_platform.platform_gateway.chat import router as chat_router
from blm_ai_platform.platform_gateway.mcp import router as mcp_router
from blm_ai_platform.platform_gateway.skills import router as skills_router
from blm_ai_platform.platform_gateway.agents import router as agents_router
from blm_ai_platform.platform_gateway.agent_runs import router as agent_runs_router
from blm_ai_platform.platform_gateway.agent_execution import router as agent_execution_router
from blm_ai_platform.platform_gateway.agent_actions import router as agent_actions_router, process_actions
from blm_ai_platform.platform_gateway.agent_tasks import router as agent_tasks_router, chat_router as agent_chat_router
from blm_ai_platform.platform_gateway.agent_releases import router as agent_releases_router, process_evaluations
from blm_ai_platform.shared.app_factory import create_service_app

app = create_service_app(
    "platform-gateway",
    description="BLM AI 平台网关，提供模型配置、发布与审批、个人Key、流式及非流式模型网关、私有文本Chat与预算用量管理",
)

foundation_lifespan = app.router.lifespan_context


async def delivery_tasks(application):
    request = SimpleNamespace(app=application)
    from blm_ai_platform.workers.agent_store import RunStore
    while True:
        try:
            if application.state.settings.agent_sandbox_enabled:
                await process_actions(request)
            if application.state.settings.agent_runtime_enabled:
                await process_evaluations(request)
            if application.state.settings.agent_sandbox_enabled or application.state.settings.agent_runtime_enabled:
                store = RunStore(application.state.storage.session_factory)
                if application.state.storage.redis is not None:
                    for message in await store.claim_outbox():
                        await application.state.storage.redis.publish("blm:agent:ready", str(message["run_id"]))
                        await store.acknowledge(message["id"], message["token"])
        except Exception:
            # 扫描失败保持持久状态，不输出入参、凭据及SQL正文
            logging.getLogger(__name__).error("Agent delivery scan failed; durable records retained")
        await asyncio.sleep(1)


@asynccontextmanager
async def lifespan(application):
    """厂商使用专用连接池，不改变内部服务调用的超时和凭据边界"""
    async with foundation_lifespan(application):
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(60, connect=5),
            limits=httpx.Limits(max_connections=8, max_keepalive_connections=4),
            trust_env=False, follow_redirects=False,
        ) as client:
            application.state.model_client = ModelClient(client)
            async with anyio.create_task_group() as tasks:
                application.state.chat_tasks = tasks
                if application.state.settings.agent_definitions_enabled:
                    tasks.start_soon(delivery_tasks, application)
                try:
                    yield
                finally:
                    tasks.cancel_scope.cancel()


app.router.lifespan_context = lifespan
app.include_router(access_router)
app.include_router(invocation_router)
app.include_router(compat_router)
app.include_router(chat_router)
app.include_router(mcp_router)
app.include_router(skills_router)
app.include_router(agents_router)
app.include_router(agent_runs_router)
app.include_router(agent_execution_router)
app.include_router(agent_actions_router)
app.include_router(agent_tasks_router)
app.include_router(agent_chat_router)
app.include_router(agent_releases_router)
app.include_router(router)
