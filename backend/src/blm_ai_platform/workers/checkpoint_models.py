"""沙箱执行检查点；通过 run_id 继承任务归属，不另设业务 owner。"""

import sqlalchemy as sa
from sqlalchemy.dialects.mysql import MEDIUMTEXT

from blm_ai_platform.platform_gateway.invocation_models import column, identity
from blm_ai_platform.platform_gateway.models import audit_columns

metadata = sa.MetaData()

checkpoint = sa.Table("od_agent_checkpoint", metadata, identity(),
    column("run_id", sa.BigInteger, "任务ID"),
    column("checkpoint_seq", sa.BigInteger, "检查点序号"),
    column("parent_seq", sa.BigInteger, "父检查点序号"),
    column("checkpoint_key", sa.String(300), "检查点标识", ""),
    column("parent_key", sa.String(300), "父检查点标识", ""),
    column("fence_token", sa.BigInteger, "执行栅栏令牌"),
    column("serializer_version", sa.Integer, "序列化版本"),
    sa.Column("state", MEDIUMTEXT, nullable=True, comment="状态封套"),
    sa.Column("metadata_payload", MEDIUMTEXT, nullable=True, comment="元数据封套"),
    *audit_columns(), comment="Agent检查点表")
sa.UniqueConstraint(checkpoint.c.tenant_id, checkpoint.c.run_id, checkpoint.c.checkpoint_seq,
    name="uq_agent_checkpoint_seq")
sa.Index("uq_agent_checkpoint_key", checkpoint.c.tenant_id, checkpoint.c.run_id,
    checkpoint.c.checkpoint_key, unique=True, mysql_length={"checkpoint_key": 64})

pending_write = sa.Table("od_agent_pending_write", metadata, identity(),
    column("run_id", sa.BigInteger, "任务ID"),
    column("checkpoint_seq", sa.BigInteger, "检查点序号"),
    column("identity_hash", sa.String(300), "写入标识摘要", ""),
    column("task_key", sa.String(300), "图任务标识", ""),
    column("task_path", sa.String(300), "图任务路径", ""),
    column("channel", sa.String(300), "状态通道", ""),
    column("write_index", sa.Integer, "写入序号"),
    column("fence_token", sa.BigInteger, "执行栅栏令牌"),
    sa.Column("value", MEDIUMTEXT, nullable=True, comment="写入值封套"),
    *audit_columns(), comment="Agent待合并状态表")
sa.Index("uq_agent_pending_identity", pending_write.c.tenant_id, pending_write.c.run_id,
    pending_write.c.identity_hash, unique=True, mysql_length={"identity_hash": 64})
sa.Index("ix_agent_pending_checkpoint", pending_write.c.run_id, pending_write.c.checkpoint_seq)

step = sa.Table("od_agent_step", metadata, identity(),
    column("run_id", sa.BigInteger, "任务ID"),
    column("checkpoint_seq", sa.BigInteger, "输入检查点序号"),
    column("task_key", sa.String(300), "图任务标识", ""),
    column("node_key", sa.String(300), "节点名称", ""),
    column("status", sa.Integer, "状态：0=未设置/1=完成"),
    column("fence_token", sa.BigInteger, "执行栅栏令牌"),
    sa.Column("output", sa.JSON, nullable=True, comment="沙箱节点结果"),
    *audit_columns(), comment="Agent沙箱步骤表")
sa.Index("uq_agent_step_task", step.c.tenant_id, step.c.run_id, step.c.task_key,
    unique=True, mysql_length={"task_key": 64})
