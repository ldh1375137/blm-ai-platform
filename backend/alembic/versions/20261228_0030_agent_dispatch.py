"""M2 任务、事务事件及调度消息；不开放运行入口或授予正式执行资格。"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import DATETIME

revision = "20261228_0030"
down_revision = "20261228_0029"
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
    op.create_table("od_agent_run", ident(),
        col("agent_id", sa.BigInteger, "AgentID"), col("agent_version_id", sa.BigInteger, "Agent版本ID"),
        col("artifact_hash", sa.String(300), "产物摘要", ""), col("initiator_user_id", sa.BigInteger, "发起人ID"),
        col("department_id", sa.BigInteger, "部门ID"), col("budget_subject_id", sa.BigInteger, "预算主体ID"),
        col("source", sa.String(300), "任务来源", ""), col("request_key", sa.String(300), "请求幂等键", ""),
        sa.Column("input", sa.JSON, nullable=True, comment="任务输入"),
        col("run_mode", sa.Integer, "运行模式：0=未设置/1=正式/2=沙箱"),
        col("status", sa.Integer, "状态：1=排队/2=执行中/3=完成/4=失败/5=取消"),
        col("cancel_requested", sa.Integer, "是否请求取消"), col("lease_owner", sa.String(300), "租约持有者", ""),
        col("fence_token", sa.BigInteger, "执行栅栏令牌"),
        col("lease_until", sa.DateTime, "租约到期UTC", sa.text("'1970-01-01 00:00:00'")),
        col("deadline_at", sa.DateTime, "任务截止UTC", sa.text("'1970-01-01 00:00:00'")),
        col("event_sequence", sa.BigInteger, "最后事件序号"), col("error_code", sa.String(300), "错误码", ""),
        *common(), comment="Agent任务表")
    op.create_index("uq_agent_run_request", "od_agent_run", ["tenant_id", "initiator_user_id", "request_key"],
        unique=True, mysql_length={"request_key": 64})
    op.create_index("ix_agent_run_claim", "od_agent_run", ["status", "lease_until", "id"])
    op.create_index("ix_agent_run_user", "od_agent_run", ["tenant_id", "initiator_user_id", "id"])
    op.create_table("od_agent_event", ident(), col("run_id", sa.BigInteger, "任务ID"),
        col("sequence", sa.BigInteger, "运行内事件序号"), col("event_type", sa.String(300), "事件类型", ""),
        sa.Column("payload", sa.JSON, nullable=True, comment="业务事件摘要"),
        col("emitted_at", sa.DateTime, "事件时间UTC", sa.text("CURRENT_TIMESTAMP")), *common(),
        sa.UniqueConstraint("tenant_id", "run_id", "sequence", name="uq_agent_event_sequence"), comment="Agent运行事件表")
    op.create_table("od_agent_outbox", ident(), col("run_id", sa.BigInteger, "任务ID"),
        col("event_id", sa.BigInteger, "事件ID"), col("topic", sa.String(300), "消息主题", ""),
        sa.Column("payload", sa.JSON, nullable=True, comment="调度消息"),
        col("status", sa.Integer, "状态：0=待投递/1=投递中/2=已确认/3=待人工核对"),
        col("retry_count", sa.Integer, "投递尝试次数"),
        col("next_attempt_at", sa.DateTime, "下次投递UTC", sa.text("CURRENT_TIMESTAMP")),
        *common(), comment="Agent调度消息表")
    op.create_index("uq_agent_outbox_event", "od_agent_outbox", ["tenant_id", "event_id", "topic"],
        unique=True, mysql_length={"topic": 64})
    op.create_index("ix_agent_outbox_scan", "od_agent_outbox", ["status", "next_attempt_at", "id"])


def downgrade():
    raise RuntimeError("任务和事件须保留，不自动删除运行记录")
