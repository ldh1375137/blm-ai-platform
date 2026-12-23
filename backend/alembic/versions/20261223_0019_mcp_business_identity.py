"""业务数据范围改为绑定业务账号，旧手工授权不自动转换为账号身份"""

from alembic import op
import sqlalchemy as sa

revision = "20261223_0019"
down_revision = "20261223_0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("fd_mcp_business_scope", sa.Column("business_user_id", sa.BigInteger,
        nullable=False, server_default="0", comment="绑定的WMS用户ID，0表示未绑定"))
    op.add_column("fd_mcp_business_scope", sa.Column("business_tenant_id", sa.BigInteger,
        nullable=False, server_default="0", comment="绑定用户的业务租户ID"))
    op.add_column("fd_mcp_business_scope", sa.Column("business_system", sa.String(300),
        nullable=False, server_default="", comment="业务权限系统WMS或AMS"))


def downgrade() -> None:
    raise RuntimeError("不能自动退回超管全部数据和手工资源授权模式")
