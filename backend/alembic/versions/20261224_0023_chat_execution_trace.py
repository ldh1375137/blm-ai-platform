"""保存Chat回答的实际调用链路"""

from alembic import op
import sqlalchemy as sa

revision = "20261224_0023"
down_revision = "20261223_0022"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("od_chat_run", sa.Column("execution_trace", sa.JSON, nullable=True, comment="调用链路明细"))


def downgrade():
    op.drop_column("od_chat_run", "execution_trace")
