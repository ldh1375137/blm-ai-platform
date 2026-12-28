"""Agent 定义、不可变候选版本与管理审计，共享配置按租户隔离。"""

import sqlalchemy as sa

from blm_ai_platform.platform_gateway.invocation_models import column, identity
from blm_ai_platform.platform_gateway.models import audit_columns

metadata = sa.MetaData()

agent = sa.Table(
    "fd_agent", metadata, identity(),
    column("code", sa.String(300), "Agent编码", ""),
    column("name", sa.String(300), "Agent名称", ""),
    sa.Column("description", sa.Text, nullable=True, comment="用途说明"),
    sa.Column("draft", sa.JSON, nullable=True, comment="草稿配置"),
    column("published_version_id", sa.BigInteger, "当前发布版本ID"),
    column("status", sa.Integer, "状态：0=草稿/1=已发布/2=已停用"),
    column("eval_suite_id", sa.BigInteger, "当前必测评测集ID"),
    *audit_columns(), comment="Agent定义表",
)
sa.Index("uq_agent_code", agent.c.tenant_id, agent.c.code, unique=True, mysql_length={"code": 100})
sa.Index("ix_agent_status", agent.c.tenant_id, agent.c.status, agent.c.id)

agent_version = sa.Table(
    "fd_agent_version", metadata, identity(),
    column("agent_id", sa.BigInteger, "AgentID"),
    column("version_no", sa.BigInteger, "候选版本号"),
    sa.Column("artifact", sa.JSON, nullable=True, comment="版本产物"),
    column("artifact_hash", sa.String(300), "产物摘要", ""),
    column("schema_version", sa.Integer, "产物结构版本"),
    column("gate_policy_version", sa.BigInteger, "发布门禁策略版本"),
    *audit_columns(), comment="Agent版本表",
)
sa.UniqueConstraint(agent_version.c.tenant_id, agent_version.c.agent_id,
    agent_version.c.version_no, name="uq_agent_version")

agent_audit = sa.Table(
    "sys_agent_audit", metadata, identity(),
    column("agent_id", sa.BigInteger, "AgentID"),
    column("version_id", sa.BigInteger, "版本ID"),
    column("run_id", sa.BigInteger, "运行ID"),
    column("actor_user_id", sa.BigInteger, "操作人ID"),
    column("action", sa.String(300), "操作名称", ""),
    column("request_id", sa.String(300), "请求ID", ""),
    sa.Column("before_summary", sa.JSON, nullable=True, comment="变更前摘要"),
    sa.Column("after_summary", sa.JSON, nullable=True, comment="变更后摘要"),
    column("result", sa.Integer, "结果：0=未完成/1=成功"),
    *audit_columns(), comment="Agent操作日志表",
)
sa.Index("ix_agent_audit", agent_audit.c.tenant_id, agent_audit.c.agent_id,
    agent_audit.c.create_date, agent_audit.c.id)
