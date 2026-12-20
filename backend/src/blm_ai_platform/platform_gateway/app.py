"""平台网关的独立 ASGI 应用入口"""

from blm_ai_platform.shared.app_factory import create_service_app

app = create_service_app(
    "platform-gateway",
    description="BLM AI 平台网关，承载模型资源与员工使用治理；当前提供基础健康接口",
)
