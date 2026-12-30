"""合并逻辑模型菜单并保留旧发布入口的角色可见范围"""

import secrets

import sqlalchemy as sa
from alembic import op

revision = "20261230_0036"
down_revision = "20261230_0035"
branch_labels = None
depends_on = None


def upgrade():
    db = op.get_bind()
    db.execute(sa.text("""
        UPDATE sys_menu SET name = '逻辑模型'
        WHERE id = 102 AND tenant_id = 0 AND path = '/model-catalog' AND is_deleted = 0
    """))
    links = db.execute(sa.text("""
        SELECT old.role_id, merged.id AS merged_id, merged.is_deleted AS merged_deleted
        FROM sys_role_menu old
        JOIN sys_menu source ON source.id = old.menu_id AND source.tenant_id = old.tenant_id
        JOIN sys_menu target ON target.id = 102 AND target.tenant_id = old.tenant_id
            AND target.path = '/model-catalog' AND target.is_deleted = 0
        LEFT JOIN sys_role_menu merged ON merged.role_id = old.role_id AND merged.menu_id = target.id
            AND merged.tenant_id = old.tenant_id
        WHERE old.tenant_id = 0 AND old.menu_id = 202 AND old.is_deleted = 0
            AND source.path = '/model-publishing' AND source.is_deleted = 0 AND source.visible = 1 AND source.status = 1
    """)).mappings().all()
    for link in links:
        if link["merged_id"] is None:
            db.execute(sa.text("""
                INSERT INTO sys_role_menu (id, role_id, menu_id, create_user_name, modify_user_name)
                VALUES (:id, :role_id, 102, 'migration-0036', 'migration-0036')
            """), {"id": secrets.randbelow(2**63 - 1) + 1, "role_id": link["role_id"]})
        elif link["merged_deleted"]:
            db.execute(sa.text("""
                UPDATE sys_role_menu SET is_deleted = 0, modify_user_name = 'migration-0036'
                WHERE id = :id
            """), {"id": link["merged_id"]})
    db.execute(sa.text("""
        UPDATE sys_role_menu SET is_deleted = 1, modify_user_name = 'migration-0036'
        WHERE tenant_id = 0 AND menu_id = 202 AND is_deleted = 0
            AND EXISTS (SELECT 1 FROM sys_menu WHERE id = 202 AND path = '/model-publishing' AND is_deleted = 0)
    """))
    db.execute(sa.text("""
        UPDATE sys_menu SET is_deleted = 1, modify_user_name = 'migration-0036'
        WHERE id = 202 AND tenant_id = 0 AND path = '/model-publishing' AND is_deleted = 0
    """))


def downgrade():
    op.execute("""
        UPDATE sys_menu SET name = '内部模型'
        WHERE id = 102 AND tenant_id = 0 AND path = '/model-catalog' AND name = '逻辑模型'
    """)
    op.execute("""
        UPDATE sys_menu SET is_deleted = 0
        WHERE id = 202 AND tenant_id = 0 AND path = '/model-publishing' AND modify_user_name = 'migration-0036'
    """)
    op.execute("""
        UPDATE sys_role_menu SET is_deleted = CASE WHEN menu_id = 202 THEN 0 ELSE 1 END
        WHERE tenant_id = 0 AND menu_id IN (102, 202) AND modify_user_name = 'migration-0036'
    """)
