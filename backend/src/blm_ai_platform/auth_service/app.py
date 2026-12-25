"""认证服务的独立 ASGI 应用入口"""

from blm_ai_platform.auth_service.governance import router as governance_router
from blm_ai_platform.auth_service.routes import router
from blm_ai_platform.auth_service.feishu import router as feishu_router
from blm_ai_platform.auth_service.feishu_qr import router as qr_router
from blm_ai_platform.auth_service.feishu_directory import router as directory_router
from blm_ai_platform.auth_service.internal import router as internal_router
from blm_ai_platform.auth_service.internal import principal_router
from blm_ai_platform.auth_service.management import router as management_router
from blm_ai_platform.auth_service.system import router as system_router
from blm_ai_platform.shared.app_factory import create_service_app

app = create_service_app(
    "auth-service",
    description="BLM AI 认证服务，提供飞书员工登录、会话和当前员工查询",
)
app.include_router(router)
app.include_router(feishu_router)
app.include_router(qr_router)
app.include_router(directory_router)
app.include_router(internal_router)
app.include_router(principal_router)
app.include_router(management_router)
app.include_router(system_router)

app.include_router(governance_router)
