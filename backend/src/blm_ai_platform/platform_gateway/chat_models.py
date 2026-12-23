"""员工私有文本会话；owner_user_id为员工主体，不使用仓储业务owner"""

import sqlalchemy as sa

from blm_ai_platform.platform_gateway.invocation_models import column, identity
from blm_ai_platform.platform_gateway.models import audit_columns

metadata = sa.MetaData()

conversation = sa.Table(
    "od_chat_conversation", metadata, identity(),
    column("owner_user_id", sa.BigInteger, "归属员工ID，管理员和部门负责人不扩大正文权限"),
    column("title", sa.String(300), "会话标题，首条用户输入本地截取", ""),
    column("active_run_id", sa.BigInteger, "当前运行ID，0为无运行；同一会话串行"),
    column("next_sequence", sa.BigInteger, "下一消息顺序号", "1"),
    *audit_columns(), comment="员工私有会话，逻辑删除时同步清空正文",
)
sa.Index("ix_chat_conversation_owner", conversation.c.tenant_id, conversation.c.owner_user_id,
         conversation.c.is_deleted, conversation.c.modify_date, conversation.c.id)

message = sa.Table(
    "od_chat_message", metadata, identity(),
    column("conversation_id", sa.BigInteger, "会话ID，逻辑关联"),
    column("owner_user_id", sa.BigInteger, "归属员工ID"),
    column("sequence", sa.BigInteger, "会话内顺序号"),
    column("role", sa.Integer, "角色：1=用户/2=助手"),
    sa.Column("content", sa.Text, nullable=True, comment="纯文本正文，不记录在日志；删除会话时清空"),
    column("run_id", sa.BigInteger, "所属运行ID"),
    column("in_context", sa.Integer, "上下文有效：0=否/1=是；仅成功回答参与后续上下文"),
    *audit_columns(), comment="内部Chat消息；外部兼容API不写入此表",
)
sa.UniqueConstraint(message.c.tenant_id, message.c.conversation_id, message.c.sequence, name="uq_chat_message_sequence")

run = sa.Table(
    "od_chat_run", metadata, identity(),
    column("conversation_id", sa.BigInteger, "会话ID"),
    column("owner_user_id", sa.BigInteger, "归属员工ID"),
    column("request_key", sa.String(300), "提交幂等UUID，重连不重调模型", ""),
    column("payload_digest", sa.String(300), "提交参数SHA256摘要，防止幂等键复用", ""),
    column("user_message_id", sa.BigInteger, "本轮用户消息ID，重新生成复用该消息"),
    column("assistant_message_id", sa.BigInteger, "本次助手消息ID，保留重新生成的历史版本"),
    column("model", sa.String(300), "用户选择的逻辑模型编码", ""),
    column("actual_model", sa.String(300), "本次实际厂商模型，不包含密钥", ""),
    column("status", sa.Integer, "状态：1=created/2=running/3=succeeded/4=failed/5=cancelled/6=interrupted", "1"),
    column("cancel_requested", sa.Integer, "停止请求：0=否/1=是"),
    column("attempt_id", sa.BigInteger, "模型网关调用账本ID，预占前为0"),
    column("error_code", sa.String(300), "公开错误码，不保存厂商错误正文", ""),
    column("error_message", sa.String(1000), "受控错误说明", ""),
    *audit_columns(), comment="Chat运行快照，SSE重连只订阅该运行；预算以调用账本为准",
)
sa.Index("uq_chat_run_request", run.c.tenant_id, run.c.owner_user_id, run.c.request_key,
         unique=True, mysql_length={"request_key": 36})
sa.Index("ix_chat_run_conversation", run.c.tenant_id, run.c.conversation_id, run.c.id)
