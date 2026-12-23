"""MCP 网关的独立 ASGI 应用入口"""

from contextlib import asynccontextmanager

import httpx

from blm_ai_platform.mcp_gateway.routes import router
from blm_ai_platform.mcp_gateway.business import router as business_router
from blm_ai_platform.mcp_gateway.business_authorization import router as authorization_router
from blm_ai_platform.shared.app_factory import create_service_app

app = create_service_app(
    "mcp-gateway",
    description="BLM AI MCP 网关，提供固定服务登记、工具发现、版本发布、ACL及受控只读调用",
)

foundation_lifespan = app.router.lifespan_context


@asynccontextmanager
async def lifespan(application):
    async with foundation_lifespan(application):
        async with httpx.AsyncClient(timeout=httpx.Timeout(20, connect=3), trust_env=False, follow_redirects=False,
            limits=httpx.Limits(max_connections=8, max_keepalive_connections=4)) as client:
            application.state.mcp_http = client
            yield


app.router.lifespan_context = lifespan
app.include_router(router)
app.include_router(business_router)
app.include_router(authorization_router)
