"""Agent执行凭据、沙箱动作与发布评测记录"""

import sqlalchemy as sa

from blm_ai_platform.platform_gateway.invocation_models import column, identity
from blm_ai_platform.platform_gateway.models import audit_columns

metadata = sa.MetaData()

operation = sa.Table("od_agent_operation", metadata, identity(),
    column("run_id", sa.BigInteger, "任务ID"),
    column("operation_key", sa.String(300), "步骤幂等标识", ""),
    column("kind", sa.String(300), "执行类型", ""),
    column("status", sa.Integer, "状态：1=执行中/2=完成/3=结果未知"),
    column("attempt_id", sa.BigInteger, "模型尝试ID"),
    column("duration_ms", sa.BigInteger, "耗时毫秒"),
    sa.Column("output", sa.JSON, nullable=True, comment="执行结果"),
    *audit_columns(), comment="Agent执行凭据表")
sa.Index("uq_agent_operation", operation.c.tenant_id, operation.c.run_id, operation.c.operation_key,
    unique=True, mysql_length={"operation_key": 100})

action = sa.Table("od_agent_action", metadata, identity(),
    column("run_id", sa.BigInteger, "任务ID"),
    column("proposal_hash", sa.String(300), "提案摘要", ""),
    sa.Column("parameters", sa.JSON, nullable=True, comment="固定动作参数"),
    column("status", sa.Integer, "状态：1=待审批/2=批准/3=拒绝/4=过期/5=成功/6=核验中"),
    column("approver_user_id", sa.BigInteger, "审批人ID"),
    column("expires_at", sa.DateTime, "审批到期UTC", sa.text("'1970-01-01 00:00:00'")),
    column("decision_key", sa.String(300), "审批请求标识", ""),
    column("reason", sa.String(300), "审批意见", ""),
    *audit_columns(), comment="Agent动作审批表")
sa.UniqueConstraint(action.c.tenant_id, action.c.run_id, name="uq_agent_action_run")

receipt = sa.Table("od_agent_sandbox_receipt", metadata, identity(),
    column("action_id", sa.BigInteger, "动作ID"),
    column("proposal_hash", sa.String(300), "提案摘要", ""),
    sa.Column("result", sa.JSON, nullable=True, comment="沙箱业务回执"),
    *audit_columns(), comment="Agent沙箱回执表")
sa.UniqueConstraint(receipt.c.tenant_id, receipt.c.action_id, name="uq_agent_receipt_action")

eval_suite = sa.Table("fd_agent_eval_suite", metadata, identity(),
    column("agent_id", sa.BigInteger, "AgentID"),
    column("suite_hash", sa.String(300), "评测集摘要", ""),
    sa.Column("cases", sa.JSON, nullable=True, comment="不可变用例集"),
    column("policy_version", sa.BigInteger, "门禁策略版本"),
    *audit_columns(), comment="Agent评测集表")

evaluation = sa.Table("od_agent_evaluation", metadata, identity(),
    column("agent_id", sa.BigInteger, "AgentID"),
    column("request_key", sa.String(64), "评测请求标识", ""),
    column("version_id", sa.BigInteger, "版本ID"),
    column("suite_id", sa.BigInteger, "评测集ID"),
    column("artifact_hash", sa.String(300), "产物摘要", ""),
    column("suite_hash", sa.String(300), "评测集摘要", ""),
    column("policy_version", sa.BigInteger, "门禁策略版本"),
    column("environment", sa.Integer, "执行环境"),
    column("executor_user_id", sa.BigInteger, "执行人ID"),
    column("status", sa.Integer, "状态：1=执行中/2=通过/3=失败"),
    sa.Column("results", sa.JSON, nullable=True, comment="断言结果"),
    column("valid_until", sa.DateTime, "证据到期UTC", sa.text("'1970-01-01 00:00:00'")),
    *audit_columns(), comment="Agent评测执行表")
sa.Index("ix_agent_eval_version", evaluation.c.tenant_id, evaluation.c.version_id, evaluation.c.id)
sa.UniqueConstraint(evaluation.c.tenant_id, evaluation.c.executor_user_id, evaluation.c.request_key,
    name="uq_agent_eval_request")
