"""员工私有文本会话；owner_user_id为员工主体，不使用仓储业务owner"""

import sqlalchemy as sa
from sqlalchemy.dialects.mysql import MEDIUMTEXT

from blm_ai_platform.platform_gateway.invocation_models import column, identity
from blm_ai_platform.platform_gateway.models import audit_columns

metadata = sa.MetaData()

conversation = sa.Table(
    "od_chat_conversation", metadata, identity(),
    sa.Column("chat_config", sa.JSON(), nullable=True, comment="对话模式与能力引用"),
    column("owner_user_id", sa.BigInteger, "所属用户ID"),
    column("title", sa.String(300), "会话标题", ""),
    column("active_run_id", sa.BigInteger, "当前执行ID"),
    column("next_sequence", sa.BigInteger, "下一消息顺序号", "1"),
    *audit_columns(), comment="会话表",
)
sa.Index("ix_chat_conversation_owner", conversation.c.tenant_id, conversation.c.owner_user_id,
         conversation.c.is_deleted, conversation.c.modify_date, conversation.c.id)

message = sa.Table(
    "od_chat_message", metadata, identity(),
    column("conversation_id", sa.BigInteger, "会话ID"),
    column("owner_user_id", sa.BigInteger, "归属员工ID"),
    column("sequence", sa.BigInteger, "会话内顺序号"),
    column("role", sa.Integer, "角色：1=用户/2=助手"),
    sa.Column("content", sa.Text().with_variant(MEDIUMTEXT(), "mysql"), nullable=True, comment="消息内容"),
    column("run_id", sa.BigInteger, "所属运行ID"),
    column("in_context", sa.Integer, "参与上下文：0=否/1=是"),
    *audit_columns(), comment="会话消息表",
)
sa.UniqueConstraint(message.c.tenant_id, message.c.conversation_id, message.c.sequence, name="uq_chat_message_sequence")

feedback = sa.Table(
    "od_chat_feedback", metadata,
    sa.Column("message_id", sa.BigInteger, primary_key=True, comment="回答消息ID"),
    column("owner_user_id", sa.BigInteger, "反馈人ID"),
    column("tenant_id", sa.BigInteger, "租户ID"),
    column("rating", sa.Integer, "反馈：1=有帮助/2=无帮助/0=撤回"),
    sa.Column("modify_date", sa.DateTime, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP"), comment="反馈更新时间UTC"),
    comment="会话回答反馈表",
)

run = sa.Table(
    "od_chat_run", metadata, identity(),
    sa.Column("chat_config", sa.JSON(), nullable=True, comment="对话模式与能力引用"),
    column("conversation_id", sa.BigInteger, "会话ID"),
    column("owner_user_id", sa.BigInteger, "归属员工ID"),
    column("request_key", sa.String(300), "提交幂等键", ""),
    column("payload_digest", sa.String(300), "请求摘要", ""),
    column("user_message_id", sa.BigInteger, "用户消息ID"),
    column("assistant_message_id", sa.BigInteger, "助手消息ID"),
    column("model", sa.String(300), "逻辑模型编码", ""),
    column("actual_model", sa.String(300), "实际模型编码", ""),
    column("status", sa.Integer, "状态：1=created/2=running/3=succeeded/4=failed/5=cancelled/6=interrupted", "1"),
    column("cancel_requested", sa.Integer, "停止请求：0=否/1=是"),
    column("attempt_id", sa.BigInteger, "调用计费ID"),
    column("error_code", sa.String(300), "错误码", ""),
    column("error_message", sa.String(1000), "错误说明", ""),
    sa.Column("execution_trace", sa.JSON, nullable=True, comment="调用链路明细"),
    column("skill_id", sa.BigInteger, "技能ID"),
    column("skill_version_id", sa.BigInteger, "技能版本ID"),
    sa.Column("skill_snapshot", sa.JSON, nullable=True, comment="本次技能内容快照"),
    *audit_columns(), comment="会话执行表",
)
sa.Index("uq_chat_run_request", run.c.tenant_id, run.c.owner_user_id, run.c.request_key,
         unique=True, mysql_length={"request_key": 36})
sa.Index("ix_chat_run_conversation", run.c.tenant_id, run.c.conversation_id, run.c.id)
