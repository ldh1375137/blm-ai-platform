"""M2固定沙箱任务与事件持久层，不开放正式任务执行"""

import sqlalchemy as sa

from blm_ai_platform.platform_gateway.invocation_models import column, identity
from blm_ai_platform.platform_gateway.models import audit_columns

metadata = sa.MetaData()

agent_run = sa.Table("od_agent_run", metadata, identity(),
    column("agent_id", sa.BigInteger, "AgentID"),
    column("agent_version_id", sa.BigInteger, "Agent版本ID"),
    column("artifact_hash", sa.String(300), "产物摘要", ""),
    column("initiator_user_id", sa.BigInteger, "发起人ID"),
    column("department_id", sa.BigInteger, "部门ID"),
    column("budget_subject_id", sa.BigInteger, "预算主体ID"),
    column("source", sa.String(300), "任务来源", ""),
    column("request_key", sa.String(300), "请求幂等键", ""),
    sa.Column("input", sa.JSON, nullable=True, comment="任务输入"),
    column("run_mode", sa.Integer, "运行模式：0=未设置/1=正式/2=沙箱"),
    column("status", sa.Integer, "状态：1=排队/2=执行中/3=完成/4=失败/5=取消"),
    column("cancel_requested", sa.Integer, "是否请求取消"),
    column("lease_owner", sa.String(300), "租约持有者", ""),
    column("fence_token", sa.BigInteger, "执行栅栏令牌"),
    column("lease_until", sa.DateTime, "租约到期UTC", sa.text("'1970-01-01 00:00:00'")),
    column("deadline_at", sa.DateTime, "任务截止UTC", sa.text("'1970-01-01 00:00:00'")),
    column("event_sequence", sa.BigInteger, "最后事件序号"),
    column("error_code", sa.String(300), "错误码", ""),
    column("trace_id", sa.String(300), "追踪ID", ""),
    column("request_id", sa.String(300), "请求ID", ""),
    column("conversation_id", sa.BigInteger, "来源会话ID"),
    *audit_columns(), comment="Agent任务表")
sa.Index("uq_agent_run_request", agent_run.c.tenant_id, agent_run.c.initiator_user_id,
    agent_run.c.request_key, unique=True, mysql_length={"request_key": 64})
sa.Index("ix_agent_run_claim", agent_run.c.status, agent_run.c.lease_until, agent_run.c.id)
sa.Index("ix_agent_run_user", agent_run.c.tenant_id, agent_run.c.initiator_user_id, agent_run.c.id)

agent_event = sa.Table("od_agent_event", metadata, identity(),
    column("run_id", sa.BigInteger, "任务ID"),
    column("sequence", sa.BigInteger, "运行内事件序号"),
    column("event_type", sa.String(300), "事件类型", ""),
    sa.Column("payload", sa.JSON, nullable=True, comment="业务事件摘要"),
    column("emitted_at", sa.DateTime, "事件时间UTC", sa.text("CURRENT_TIMESTAMP")),
    *audit_columns(), comment="Agent运行事件表")
sa.UniqueConstraint(agent_event.c.tenant_id, agent_event.c.run_id, agent_event.c.sequence,
    name="uq_agent_event_sequence")

agent_outbox = sa.Table("od_agent_outbox", metadata, identity(),
    column("run_id", sa.BigInteger, "任务ID"),
    column("event_id", sa.BigInteger, "事件ID"),
    column("topic", sa.String(300), "消息主题", ""),
    sa.Column("payload", sa.JSON, nullable=True, comment="调度消息"),
    column("status", sa.Integer, "状态：0=待投递/1=投递中/2=已确认/3=待人工核对"),
    column("retry_count", sa.Integer, "投递尝试次数"),
    column("next_attempt_at", sa.DateTime, "下次投递UTC", sa.text("CURRENT_TIMESTAMP")),
    *audit_columns(), comment="Agent调度消息表")
sa.Index("uq_agent_outbox_event", agent_outbox.c.tenant_id, agent_outbox.c.event_id,
    agent_outbox.c.topic, unique=True, mysql_length={"topic": 64})
sa.Index("ix_agent_outbox_scan", agent_outbox.c.status, agent_outbox.c.next_attempt_at, agent_outbox.c.id)
