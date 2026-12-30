"""内置 MCP 服务展示信息。"""

from alembic import op

revision = "20261230_0038"
down_revision = "20261230_0037"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE fd_mcp_builtin_catalog
        ADD COLUMN name VARCHAR(100) NOT NULL DEFAULT '' COMMENT '服务名称',
        ADD COLUMN owner VARCHAR(100) NOT NULL DEFAULT '' COMMENT '负责人'""")


def downgrade():
    op.execute("ALTER TABLE fd_mcp_builtin_catalog DROP COLUMN owner, DROP COLUMN name")
