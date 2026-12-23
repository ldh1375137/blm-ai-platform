"""新增中台用户业务数据范围，不连接或修改WMS业务库"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import DATETIME

revision = "20261223_0018"
down_revision = "20261223_0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("fd_mcp_business_scope",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, nullable=False,
            server_default="0", comment="中台用户ID"),
        sa.Column("source_digest", sa.String(300), nullable=False, server_default="",
            comment="业务库目标摘要，切换数据源后原授权不自动生效"),
        sa.Column("owners", sa.JSON, nullable=True, comment="授权货主的业务租户ID及货主ID"),
        sa.Column("warehouses", sa.JSON, nullable=True, comment="授权仓库的业务租户ID及仓库ID"),
        sa.Column("tenant_id", sa.BigInteger, nullable=False, server_default="0", comment="中台租户ID，当前单公司"),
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
        comment="中台用户业务数据授权；共享权限配置按中台租户隔离，不属于单个货主")


def downgrade() -> None:
    raise RuntimeError("业务数据授权需保留审计，不自动删除")
