"""会话和消息的执行模式，兼容历史空值。"""
from alembic import op
import sqlalchemy as sa

revision = "20261231_0046"
down_revision = "20261230_0045"


def upgrade():
    for table in ("od_chat_conversation", "od_chat_run"):
        op.add_column(table, sa.Column("chat_config", sa.JSON(), nullable=True, comment="对话模式与能力引用"))


def downgrade():
    for table in ("od_chat_run", "od_chat_conversation"):
        op.drop_column(table, "chat_config")
