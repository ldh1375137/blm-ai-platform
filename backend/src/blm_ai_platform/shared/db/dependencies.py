"""按请求提供本服务会话，事务提交由业务用例显式决定"""

from collections.abc import AsyncIterator

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from blm_ai_platform.shared.errors import AppError


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    session_factory = request.app.state.storage.session_factory
    if session_factory is None:
        raise AppError(503, "database_unconfigured", "数据库尚未配置")
    async with session_factory() as session:
        yield session
