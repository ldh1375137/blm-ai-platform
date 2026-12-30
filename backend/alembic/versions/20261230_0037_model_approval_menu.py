"""将使用审批菜单更名为模型审批"""

from alembic import op

revision = "20261230_0037"
down_revision = "20261230_0036"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        UPDATE sys_menu SET name = '模型审批'
        WHERE id = 203 AND tenant_id = 0 AND path = '/approvals' AND name = '使用审批' AND is_deleted = 0
    """)


def downgrade():
    op.execute("""
        UPDATE sys_menu SET name = '使用审批'
        WHERE id = 203 AND tenant_id = 0 AND path = '/approvals' AND name = '模型审批' AND is_deleted = 0
    """)
