"""会话回答反馈"""
from alembic import op

revision = "20261229_0033"
down_revision = "20261228_0032"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE od_chat_feedback (
        message_id BIGINT NOT NULL DEFAULT 0 COMMENT '回答消息ID',
        owner_user_id BIGINT NOT NULL DEFAULT 0 COMMENT '反馈人ID',
        tenant_id BIGINT NOT NULL DEFAULT 0 COMMENT '租户ID',
        rating INT NOT NULL DEFAULT 0 COMMENT '反馈状态',
        modify_date DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '反馈更新时间UTC',
        PRIMARY KEY (message_id)
    ) COMMENT='会话回答反馈表'""")


def downgrade():
    op.drop_table("od_chat_feedback")
