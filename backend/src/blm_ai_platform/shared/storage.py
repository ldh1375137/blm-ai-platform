"""管理服务自己的存储连接池和只读就绪检查"""

import asyncio
from typing import Literal

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker

from blm_ai_platform.shared.db.connection import create_mysql_engine
from blm_ai_platform.shared.db.schema import schema_revision_supported
from blm_ai_platform.shared.settings import ServiceSettings

type StorageStatus = Literal["ok", "not_configured", "unavailable", "version_mismatch"]


class ServiceStorage:
    """连接池只属于当前服务，不跨服务共享会话或事务"""

    def __init__(self, settings: ServiceSettings) -> None:
        self.settings = settings
        self.engine = create_mysql_engine(settings.mysql) if settings.mysql else None
        self.session_factory = async_sessionmaker(self.engine, expire_on_commit=False) if self.engine else None
        self.redis = None
        if settings.redis:
            config = settings.redis
            self.redis = Redis(
                host=config.host, port=config.port, db=config.database, username=config.username,
                password=config.password.get_secret_value(), max_connections=config.max_connections,
                socket_connect_timeout=settings.storage_check_timeout_seconds,
                socket_timeout=settings.storage_check_timeout_seconds, decode_responses=True, protocol=2,
            )

    def redis_key(self, suffix: str) -> str:
        return f"blm-ai:{self.settings.service_name}:{suffix}"

    async def check_readiness(self) -> dict[str, StorageStatus]:
        if not self.settings.storage_required:
            return {}
        checks: dict[str, StorageStatus] = {
            "mysql": "not_configured", "schema": "not_configured", "redis": "not_configured",
        }

        async def check_mysql() -> None:
            if self.engine is None:
                return
            checks["mysql"] = "unavailable"
            checks["schema"] = "unavailable"
            try:
                async with asyncio.timeout(self.settings.storage_check_timeout_seconds):
                    async with self.engine.connect() as connection:
                        await connection.execute(text("SELECT 1"))
                        checks["mysql"] = "ok"
                        checks["schema"] = "unavailable"
                        result = await connection.execute(text("SELECT version_num FROM alembic_version"))
                        revisions = set(result.scalars())
                        checks["schema"] = (
                            "ok" if len(revisions) == 1 and schema_revision_supported(next(iter(revisions)),
                                agent_definitions_enabled=self.settings.agent_definitions_enabled) else "version_mismatch"
                        )
            except (SQLAlchemyError, TimeoutError):
                if checks["mysql"] != "ok":
                    checks["mysql"] = "unavailable"

        async def check_redis() -> None:
            if self.redis is None:
                return
            try:
                async with asyncio.timeout(self.settings.storage_check_timeout_seconds):
                    checks["redis"] = "ok" if await self.redis.ping() else "unavailable"
            except (RedisError, TimeoutError):
                checks["redis"] = "unavailable"

        await asyncio.gather(check_mysql(), check_redis())
        return checks

    async def close(self) -> None:
        try:
            if self.redis is not None:
                await self.redis.aclose()
        finally:
            if self.engine is not None:
                await self.engine.dispose()
