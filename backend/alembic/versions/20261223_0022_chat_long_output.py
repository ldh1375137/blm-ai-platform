"""扩容Chat正文以保存模型长输出"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import MEDIUMTEXT

revision = "20261223_0022"
down_revision = "20261223_0021"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column("od_chat_message", "content", existing_type=sa.Text(),
                    type_=MEDIUMTEXT(), existing_nullable=True, existing_comment="消息内容")


def downgrade():
    # 回退前必须确认已有正文可容纳于TEXT，避免长消息丢失。
    op.alter_column("od_chat_message", "content", existing_type=MEDIUMTEXT(),
                    type_=sa.Text(), existing_nullable=True, existing_comment="消息内容")
