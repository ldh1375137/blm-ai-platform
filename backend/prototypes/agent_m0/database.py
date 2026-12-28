"""仅供本机 M0 使用的隔离表结构与连接，不接入现有业务数据库"""

import json
import os
import re
import secrets
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.dialects.mysql import MEDIUMTEXT
from sqlalchemy.ext.asyncio import create_async_engine

from blm_ai_platform.platform_gateway.models import audit_columns


metadata = sa.MetaData()


def column(name, kind, comment, default=""):
    return sa.Column(name, kind, nullable=False, server_default=default, comment=comment)


def table(name, comment, *columns):
    # 原型为固定租户的中台运行数据，不涉及仓储货主
    return sa.Table(name, metadata,
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False,
                  nullable=False, server_default="0", comment="记录ID"),
        *columns, *audit_columns(), comment=comment,
    )


checkpoint = table("od_m0_checkpoint", "原型检查点表",
    column("thread_key", sa.String(300), "运行标识"),
    column("namespace", sa.String(300), "检查点命名空间"),
    column("scope_hash", sa.String(300), "运行命名空间摘要"),
    column("checkpoint_key", sa.String(300), "检查点标识"),
    column("parent_key", sa.String(300), "父检查点标识"),
    column("identity_hash", sa.String(300), "检查点唯一摘要"),
    sa.Column("payload", MEDIUMTEXT, comment="检查点编码"),
    sa.Column("metadata_payload", MEDIUMTEXT, comment="元数据编码"),
)
pending_write = table("od_m0_pending_write", "原型节点写入表",
    column("checkpoint_hash", sa.String(300), "检查点摘要"),
    column("identity_hash", sa.String(300), "节点写入唯一摘要"),
    column("task_key", sa.String(300), "节点任务标识"),
    column("task_path", sa.String(300), "节点任务路径"),
    column("write_index", sa.Integer, "写入序号", "0"),
    column("channel", sa.String(300), "状态通道"),
    sa.Column("payload", MEDIUMTEXT, comment="状态值编码"),
)
action = table("od_m0_action", "原型操作表",
    column("request_key", sa.String(300), "业务请求标识"),
    column("status", sa.Integer, "状态：1=执行中/2=成功/3=核验中", "0"),
)
receipt = table("od_m0_receipt", "沙箱业务回执表",
    column("request_key", sa.String(300), "业务请求标识"),
    column("result", sa.String(300), "业务结果"),
)
audit = table("sys_m0_audit", "原型节点调用日志表",
    column("thread_key", sa.String(300), "运行标识"),
    column("node_key", sa.String(300), "节点标识"),
)
for target, key in ((checkpoint, "identity_hash"), (pending_write, "identity_hash"),
                    (action, "request_key"), (receipt, "request_key")):
    sa.Index("uq_" + target.name, target.c[key], unique=True, mysql_length=64)


def identifier():
    return secrets.randbelow(2**63 - 1) + 1


def configuration():
    value = json.loads(os.environ["BLM_M0_MYSQL"])
    if value["host"] != "127.0.0.1" or value["port"] != 3306:
        raise ValueError("原型只允许本机 MySQL")
    if not re.fullmatch(r"blm_ai_m0_\d{8}_[0-9a-f]{8}", value["database"]):
        raise ValueError("原型禁止访问中台或业务数据库")
    return value


def engine(*, bootstrap=False):
    config = configuration()
    return create_async_engine(sa.URL.create("mysql+asyncmy",
        username=config["username"], password=config["password"],
        host=config["host"], port=config["port"], database=None if bootstrap else config["database"],
        query={"charset": "utf8mb4"}),
        connect_args={"server_public_key": Path(config["public_key_file"]).read_bytes(),
                      "init_command": "SET time_zone = '+00:00'"},
        hide_parameters=True, pool_pre_ping=True,
    )


async def initialize():
    """只新建独立原型库，并向临时账号授予该库的数据权限"""
    config = configuration()
    admin = engine(bootstrap=True)
    try:
        async with admin.begin() as db:
            defaults = (await db.execute(sa.text(
                "SELECT @@default_storage_engine, @@character_set_server, VERSION()"
            ))).one()
            if defaults[0].lower() != "innodb" or defaults[1] != "utf8mb4":
                raise RuntimeError("本机默认引擎或字符集不满足原型要求，未修改默认值")
            await db.execute(sa.text("CREATE DATABASE " + config["database"]))
        store = engine()
        try:
            async with store.begin() as db:
                await db.run_sync(metadata.create_all)
        finally:
            await store.dispose()
        async with admin.begin() as db:
            await db.execute(sa.text("CREATE USER :name@'127.0.0.1' IDENTIFIED BY :password"),
                {"name": os.environ["BLM_M0_RUNNER"], "password": os.environ["BLM_M0_RUNNER_PASSWORD"]})
            name = os.environ["BLM_M0_RUNNER"]
            if not re.fullmatch(r"blmai_m0_[0-9a-f]{8}", name):
                raise ValueError("原型账号名称非法")
            await db.execute(sa.text("GRANT SELECT, INSERT, UPDATE, DELETE ON " + config["database"]
                                     + ".* TO '" + name + "'@'127.0.0.1'"))
        print(json.dumps({"database": config["database"], "tables": len(metadata.tables),
                          "mysql_version": defaults[2], "engine": defaults[0], "charset": defaults[1]}))
    finally:
        await admin.dispose()


if __name__ == "__main__":
    import asyncio
    asyncio.run(initialize())
