"""内置 MCP 配置状态"""
from alembic import op

revision = "20261230_0034"
down_revision = "20261229_0033"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE fd_mcp_builtin_catalog (
        business_system VARCHAR(3) NOT NULL COMMENT '业务系统',
        removed_tools JSON NOT NULL COMMENT '已删除工具编码',
        is_deleted INT NOT NULL DEFAULT 0 COMMENT '删除状态',
        lock_version BIGINT NOT NULL DEFAULT 0 COMMENT '版本号',
        PRIMARY KEY (business_system)
    ) COMMENT='内置MCP配置状态表'""")
    op.execute("""INSERT INTO fd_mcp_builtin_catalog (business_system, removed_tools)
        VALUES ('AMS', JSON_ARRAY()), ('WMS', JSON_ARRAY()), ('OMS', JSON_ARRAY())""")


def downgrade():
    op.drop_table("fd_mcp_builtin_catalog")
