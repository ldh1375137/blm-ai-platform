"""统一创建三个服务的应用与基础健康接口"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import version
from typing import Annotated, Literal

import httpx
from fastapi import Depends, FastAPI, Request, Response, status
from pydantic import BaseModel

from blm_ai_platform.shared.clients import InternalServiceClient, ServiceInfo
from blm_ai_platform.shared.context import RequestContextMiddleware
from blm_ai_platform.shared.errors import register_exception_handlers
from blm_ai_platform.shared.logging import configure_logging
from blm_ai_platform.shared.service_auth import ServiceClaims, require_service_scope
from blm_ai_platform.shared.settings import ServiceName, ServiceSettings, load_settings
from blm_ai_platform.shared.storage import ServiceStorage, StorageStatus


class HealthResponse(BaseModel):
    """返回服务标识及当前健康状态"""

    service: str
    status: Literal["ok", "ready", "not_ready"]
    checks: dict[str, StorageStatus] | None = None


def create_service_app(
    service_name: ServiceName, *, description: str, settings: ServiceSettings | None = None,
) -> FastAPI:
    """为指定服务创建独立应用，共用生命周期与健康接口"""
    settings = settings if settings is not None else load_settings(service_name)
    if settings.service_name != service_name:
        raise ValueError("配置与服务入口身份不一致")
    logger_name = configure_logging(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        storage = ServiceStorage(settings)
        app.state.storage = storage
        try:
            async with httpx.AsyncClient(
                timeout=settings.internal_timeout_seconds,
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
                trust_env=False,
            ) as client:
                app.state.internal_client = InternalServiceClient(settings, client)
                app.state.ready = True
                try:
                    yield
                finally:
                    app.state.ready = False
        finally:
            await storage.close()

    app = FastAPI(
        title=f"BLM AI Platform · {service_name}",
        description=description,
        version=version("blm-ai-platform"),
        lifespan=lifespan,
        docs_url="/docs" if settings.docs_enabled else None,
        redoc_url="/redoc" if settings.docs_enabled else None,
        openapi_url="/openapi.json" if settings.docs_enabled else None,
    )
    app.state.ready = False
    app.state.settings = settings
    app.add_middleware(RequestContextMiddleware, logger_name=logger_name)
    register_exception_handlers(app, logger_name)

    @app.get("/healthz", tags=["health"], summary="检查服务存活状态", response_model_exclude_none=True)
    async def healthz() -> HealthResponse:
        return HealthResponse(service=service_name, status="ok")

    @app.get(
        "/readyz",
        tags=["health"],
        summary="检查服务是否完成启动",
        description="检查启动状态、MySQL、Redis 与数据库迁移版本，不执行迁移或写入",
        response_model_exclude_none=True,
        responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": HealthResponse}},
    )
    async def readyz(request: Request, response: Response) -> HealthResponse:
        if not request.app.state.ready:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
            return HealthResponse(service=service_name, status="not_ready")
        checks = await request.app.state.storage.check_readiness()
        if any(value != "ok" for value in checks.values()):
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
            return HealthResponse(service=service_name, status="not_ready", checks=checks)
        return HealthResponse(service=service_name, status="ready", checks=checks)

    @app.get("/internal/v1/service-info", tags=["internal"], summary="读取经过服务认证的基础诊断信息")
    async def service_info(
        principal: Annotated[ServiceClaims, Depends(require_service_scope("service:inspect"))],
    ) -> ServiceInfo:
        return ServiceInfo(service=service_name, version=app.version)

    return app
