"""离线初始化首个本地管理员，密码仅通过终端隐藏输入"""

import asyncio
from argparse import ArgumentParser
from getpass import getpass

import sqlalchemy as sa
from pydantic import Field, SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from blm_ai_platform.auth_service.models import insert_local_account, platform_user
from blm_ai_platform.auth_service.passwords import hash_password
from blm_ai_platform.auth_service.schemas import CreateAccountInput
from blm_ai_platform.shared.db.connection import create_mysql_engine
from blm_ai_platform.shared.db.schema import EXPECTED_SCHEMA_REVISION
from blm_ai_platform.shared.settings import MigrationSettings


class LocalAdminInput(CreateAccountInput):
    """仅用于显式本地初始化的管理员输入，允许用户指定的短初始密码"""

    password: SecretStr = Field(min_length=1, max_length=128, repr=False)


async def initialize_admin(body: CreateAccountInput, *, local: bool = False) -> None:
    """使用专用迁移账号，仅允许空员工表初始化；数据库命名锁防止并行创建管理员"""
    mysql = MigrationSettings().mysql
    if local and (mysql.host not in {"127.0.0.1", "localhost", "::1"} or mysql.database != "blm_ai_platform"):
        raise ValueError("本地管理员初始化仅允许连接本机 blm_ai_platform 数据库")
    if isinstance(body, LocalAdminInput) and not local:
        raise ValueError("本地管理员输入必须通过显式本地初始化模式使用")
    engine = create_mysql_engine(mysql)
    try:
        async with engine.connect() as connection:
            locked = await connection.scalar(sa.text("SELECT GET_LOCK('blm-ai:bootstrap-admin', 0)"))
            if locked != 1:
                raise RuntimeError("另一个管理员初始化任务正在执行")
            try:
                revision = await connection.scalar(sa.text("SELECT version_num FROM alembic_version"))
                if revision != EXPECTED_SCHEMA_REVISION:
                    raise RuntimeError("请先完成当前版本数据库迁移")
                if await connection.scalar(sa.select(sa.func.count()).select_from(platform_user)):
                    raise RuntimeError("员工表已有账号，拒绝再次初始化管理员")
                await connection.commit()
                async with AsyncSession(bind=connection) as session:
                    async with session.begin():
                        await insert_local_account(
                            session, body.username, body.display_name, hash_password(body.password.get_secret_value()),
                            admin=True, actor_name="bootstrap",
                        )
            finally:
                await connection.execute(sa.text("SELECT RELEASE_LOCK('blm-ai:bootstrap-admin')"))
    finally:
        await engine.dispose()


def main() -> None:
    """显式运维命令，不在应用启动时创建默认账号或密码"""
    parser = ArgumentParser(description="离线初始化首个管理员")
    parser.add_argument("--local", action="store_true", help="仅限本机开发库，允许短初始密码")
    args = parser.parse_args()
    username = "admin" if args.local else input("管理员账号（3～64位英文、数字、下划线、点或横线）: ")
    display_name = "本地管理员" if args.local else input("显示名称: ")
    password = getpass("初始密码（1～128字符）: " if args.local else "初始密码（12～128字符）: ")
    confirmation = getpass("再次输入密码: ")
    if password != confirmation:
        raise SystemExit("两次密码不一致，未创建账号")
    input_model = LocalAdminInput if args.local else CreateAccountInput
    body = input_model(username=username, display_name=display_name, password=password)
    asyncio.run(initialize_admin(body, local=args.local))
    print("管理员已初始化，请通过本地登录接口登录")


if __name__ == "__main__":
    main()
