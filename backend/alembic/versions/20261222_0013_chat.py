"""冻结员工私有Chat会话、消息、运行及菜单；不调用模型，不配置默认预算"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import DATETIME

revision = "20261222_0013"
down_revision = "20261222_0012"
branch_labels = None
depends_on = None


def audit_columns() -> list[sa.Column]:
    """公司共享配置按租户隔离，不按业务owner隔离"""
    return [
        sa.Column("tenant_id", sa.BigInteger, nullable=False, server_default="0", comment="租户ID，当前单公司"),
        sa.Column("create_user_id", sa.BigInteger, nullable=False, server_default="0", comment="创建人ID"),
        sa.Column("create_date", sa.DateTime, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP"), comment="创建时间UTC"),
        sa.Column("create_user_name", sa.String(64), nullable=False, server_default="", comment="创建人"),
        sa.Column("modify_user_id", sa.BigInteger, nullable=False, server_default="0", comment="修改人ID"),
        sa.Column("modify_date", sa.DateTime, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP"), comment="修改时间UTC"),
        sa.Column("modify_user_name", sa.String(64), nullable=False, server_default="", comment="修改人"),
        sa.Column("delete_user_id", sa.BigInteger, nullable=False, server_default="0", comment="删除人ID"),
        sa.Column("delete_date", sa.DateTime, nullable=False, server_default=sa.text("'1970-01-01 00:00:00'"), comment="删除时间UTC"),
        sa.Column("delete_user_name", sa.String(64), nullable=False, server_default="", comment="删除人"),
        sa.Column("is_deleted", sa.Integer, nullable=False, server_default="0", comment="是否删除：0=否/1=是"),
        sa.Column("lock_version", sa.BigInteger, nullable=False, server_default="0", comment="配置乐观锁版本"),
        sa.Column("modify_time_stamp", DATETIME(fsp=6), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)"), comment="内部更新时间UTC"),
    ]



def column(name, kind, comment, default="0"):
    return sa.Column(name, kind, nullable=False, server_default=default, comment=comment)


def identity():
    return sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="记录ID")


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


def upgrade() -> None:
    connection = op.get_bind()
    existing = connection.execute(sa.text("SELECT path FROM fd_system_menu WHERE id=105 AND tenant_id=0")).scalar_one_or_none()
    if existing is not None and existing != "/chat":
        raise RuntimeError("菜单105已用于其他路由，请先人工核对，未执行Chat建表")
    for table in metadata.sorted_tables:
        table.create(connection)
    connection.execute(sa.text("""
        INSERT INTO fd_system_menu (id,parent_id,name,path,icon,kind,sort_order,visible,status,create_user_name,modify_user_name)
        VALUES (105,10,'Chat 对话','/chat','book',2,15,1,1,'chat-migration','chat-migration')
        ON DUPLICATE KEY UPDATE is_deleted=0,visible=1,status=1
    """))
    connection.execute(sa.text("""
        INSERT INTO fd_system_role_menu (id,role_id,menu_id,create_user_name,modify_user_name)
        SELECT UUID_SHORT(),id,105,'chat-migration','chat-migration' FROM auth_role
        WHERE tenant_id=0 AND is_deleted=0 AND status=1
        ON DUPLICATE KEY UPDATE is_deleted=0
    """))
    connection.execute(sa.text("""
        INSERT INTO auth_audit (id,action,target_id,details,create_user_name,modify_user_name)
        VALUES (UUID_SHORT(),'system:menu:chat',105,JSON_OBJECT('path','/chat'),'chat-migration','chat-migration')
    """))


def downgrade() -> None:
    raise RuntimeError("Chat包含员工正文和调用关联，不支持自动删除回退")
