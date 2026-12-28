"""沙箱 worker 检查点、待合并状态及步骤，不启用正式执行。"""

import sqlalchemy as sa
from sqlalchemy.dialects.mysql import DATETIME, MEDIUMTEXT
from alembic import op

revision = "20261228_0031"
down_revision = "20261228_0030"
branch_labels = None
depends_on = None


def col(name, kind, comment, default="0"):
    return sa.Column(name, kind, nullable=False, server_default=default, comment=comment)


def common():
    return [col("tenant_id", sa.BigInteger, "租户ID"),
        col("create_user_id", sa.BigInteger, "创建人ID"),
        col("create_date", sa.DateTime, "创建时间UTC", sa.text("CURRENT_TIMESTAMP")),
        col("create_user_name", sa.String(64), "创建人", ""),
        col("modify_user_id", sa.BigInteger, "修改人ID"),
        col("modify_date", sa.DateTime, "修改时间UTC", sa.text("CURRENT_TIMESTAMP")),
        col("modify_user_name", sa.String(64), "修改人", ""),
        col("delete_user_id", sa.BigInteger, "删除人ID"),
        col("delete_date", sa.DateTime, "删除时间UTC", sa.text("'1970-01-01 00:00:00'")),
        col("delete_user_name", sa.String(64), "删除人", ""),
        col("is_deleted", sa.Integer, "是否删除：0=否/1=是"),
        col("lock_version", sa.BigInteger, "版本号"),
        col("modify_time_stamp", DATETIME(fsp=6), "更新时间UTC",
            sa.text("CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)"))]


def ident():
    return sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="记录ID")


def upgrade():
    op.create_table("od_agent_checkpoint", ident(), col("run_id", sa.BigInteger, "任务ID"),
        col("checkpoint_seq", sa.BigInteger, "检查点序号"), col("parent_seq", sa.BigInteger, "父检查点序号"),
        col("checkpoint_key", sa.String(300), "检查点标识", ""), col("parent_key", sa.String(300), "父检查点标识", ""),
        col("fence_token", sa.BigInteger, "执行栅栏令牌"), col("serializer_version", sa.Integer, "序列化版本"),
        sa.Column("state", MEDIUMTEXT, nullable=True, comment="状态封套"),
        sa.Column("metadata_payload", MEDIUMTEXT, nullable=True, comment="元数据封套"), *common(),
        sa.UniqueConstraint("tenant_id", "run_id", "checkpoint_seq", name="uq_agent_checkpoint_seq"), comment="Agent检查点表")
    op.create_index("uq_agent_checkpoint_key", "od_agent_checkpoint", ["tenant_id", "run_id", "checkpoint_key"],
        unique=True, mysql_length={"checkpoint_key": 64})
    op.create_table("od_agent_pending_write", ident(), col("run_id", sa.BigInteger, "任务ID"),
        col("checkpoint_seq", sa.BigInteger, "检查点序号"), col("identity_hash", sa.String(300), "写入标识摘要", ""),
        col("task_key", sa.String(300), "图任务标识", ""), col("task_path", sa.String(300), "图任务路径", ""),
        col("channel", sa.String(300), "状态通道", ""), col("write_index", sa.Integer, "写入序号"),
        col("fence_token", sa.BigInteger, "执行栅栏令牌"),
        sa.Column("value", MEDIUMTEXT, nullable=True, comment="写入值封套"), *common(), comment="Agent待合并状态表")
    op.create_index("uq_agent_pending_identity", "od_agent_pending_write", ["tenant_id", "run_id", "identity_hash"],
        unique=True, mysql_length={"identity_hash": 64})
    op.create_index("ix_agent_pending_checkpoint", "od_agent_pending_write", ["run_id", "checkpoint_seq"])
    op.create_table("od_agent_step", ident(), col("run_id", sa.BigInteger, "任务ID"),
        col("checkpoint_seq", sa.BigInteger, "输入检查点序号"), col("task_key", sa.String(300), "图任务标识", ""),
        col("node_key", sa.String(300), "节点名称", ""), col("status", sa.Integer, "状态：0=未设置/1=完成"),
        col("fence_token", sa.BigInteger, "执行栅栏令牌"),
        sa.Column("output", sa.JSON, nullable=True, comment="沙箱节点结果"), *common(), comment="Agent沙箱步骤表")
    op.create_index("uq_agent_step_task", "od_agent_step", ["tenant_id", "run_id", "task_key"],
        unique=True, mysql_length={"task_key": 64})


def downgrade():
    raise RuntimeError("检查点与步骤须保留，不自动删除运行状态")
