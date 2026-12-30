"""为员工绑定独立的 OMS 货主身份。"""

from alembic import op
import sqlalchemy as sa

revision = "20261230_0039"
down_revision = "20261230_0038"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("sys_user_business_binding", sa.Column("oms_identities", sa.JSON, nullable=True, comment="OMS货主身份列表"))


def downgrade():
    op.drop_column("sys_user_business_binding", "oms_identities")
