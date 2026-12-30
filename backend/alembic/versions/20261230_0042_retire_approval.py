"""停用模型审批菜单"""
from alembic import op

revision = "20261230_0042"
down_revision = "20261230_0041"


def upgrade():
    op.execute("UPDATE sys_menu SET is_deleted=1 WHERE id=203 AND path='/approvals' AND tenant_id=0")
    op.execute("UPDATE sys_role_menu SET is_deleted=1 WHERE menu_id=203 AND tenant_id=0")


def downgrade():
    raise RuntimeError("通过前向迁移恢复")
