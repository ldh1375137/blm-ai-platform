"""访问组绑定所属用户、审批来源与有效期。"""
from alembic import op
import sqlalchemy as sa

revision = "20261225_0027"
down_revision = "20261225_0026"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("fd_access_group", sa.Column("user_id", sa.BigInteger(), nullable=False, server_default="0", comment="所属用户ID"))
    op.add_column("fd_access_group", sa.Column("approval_id", sa.BigInteger(), nullable=False, server_default="0", comment="审批来源ID"))
    op.add_column("fd_access_group", sa.Column("valid_until", sa.DateTime(), nullable=False, server_default=sa.text("'1970-01-01 00:00:00'"), comment="有效期UTC"))


def downgrade():
    raise RuntimeError("访问组所属关系与有效期不得隐式移除，请协调备份回退")
