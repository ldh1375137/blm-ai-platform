"""为当前服务创建异步 MySQL 引擎，不自动建表"""

from pathlib import Path

from sqlalchemy import URL
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from blm_ai_platform.shared.settings import MySQLSettings


def mysql_url(settings: MySQLSettings) -> URL:
    return URL.create(
        "mysql+asyncmy", username=settings.username, password=settings.password.get_secret_value(),
        host=settings.host, port=settings.port, database=settings.database, query={"charset": "utf8mb4"},
    )


def create_mysql_engine(settings: MySQLSettings) -> AsyncEngine:
    connect_args: dict[str, object] = {
        "connect_timeout": settings.connect_timeout_seconds,
        "init_command": "SET time_zone = '+00:00'",
    }
    if settings.server_public_key_file:
        connect_args["server_public_key"] = Path(settings.server_public_key_file).read_bytes()
    return create_async_engine(
        mysql_url(settings), pool_size=settings.pool_size, max_overflow=settings.max_overflow,
        pool_timeout=settings.connect_timeout_seconds, pool_recycle=1800, pool_pre_ping=True,
        connect_args=connect_args,
        echo=False, hide_parameters=True,
    )
