"""独立迁移入口，只读取专用迁移配置，不由应用启动调用"""

import asyncio

from alembic import context

from blm_ai_platform.shared.db.connection import create_mysql_engine, mysql_url
from blm_ai_platform.shared.settings import MigrationSettings

settings = MigrationSettings()


def run_migrations(connection) -> None:
    context.configure(connection=connection, target_metadata=None, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def run_online() -> None:
    engine = create_mysql_engine(settings.mysql)
    try:
        async with engine.connect() as connection:
            await connection.run_sync(run_migrations)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    context.configure(url=mysql_url(settings.mysql), target_metadata=None, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(run_online())
