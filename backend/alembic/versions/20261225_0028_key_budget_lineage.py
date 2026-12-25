"""密钥轮换继承预算主体，保留本月已用与在途预占。"""
from alembic import op
import sqlalchemy as sa

revision = "20261225_0028"
down_revision = "20261225_0027"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("fd_virtual_key", sa.Column("budget_subject_id", sa.BigInteger(), nullable=False, server_default="0", comment="密钥预算主体ID"))
    op.execute("UPDATE fd_virtual_key SET budget_subject_id=id WHERE budget_subject_id=0")


def downgrade():
    raise RuntimeError("预算主体承载密钥轮换前后的用量，请协调备份回退")
