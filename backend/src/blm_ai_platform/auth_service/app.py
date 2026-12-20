"""认证服务的独立 ASGI 应用入口"""

from blm_ai_platform.shared.app_factory import create_service_app

app = create_service_app(
    "auth-service",
    description="BLM AI 认证服务，承载员工身份、组织与权限；当前提供基础健康接口",
)
