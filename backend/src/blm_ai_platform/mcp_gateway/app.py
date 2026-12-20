"""MCP 网关的独立 ASGI 应用入口"""

from blm_ai_platform.shared.app_factory import create_service_app

app = create_service_app(
    "mcp-gateway",
    description="BLM AI MCP 网关，承载工具资源管理与受控执行；当前提供基础健康接口",
)
