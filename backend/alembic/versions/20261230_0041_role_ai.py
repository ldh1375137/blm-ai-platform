"""角色资源和系统菜单"""
from alembic import op

revision = "20261230_0041"
down_revision = "20261230_0040"


def upgrade():
    op.execute('''CREATE TABLE fd_role_ai_resource (
        role_id BIGINT NOT NULL COMMENT '角色ID',
        resource_type VARCHAR(32) NOT NULL COMMENT '资源类型',
        resource_id VARCHAR(256) NOT NULL COMMENT '资源ID',
        created_by BIGINT NOT NULL COMMENT '创建人',
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
        PRIMARY KEY(role_id,resource_type,resource_id)
    ) COLLATE utf8mb4_bin COMMENT '角色AI资源表' ''')
    op.execute("UPDATE sys_menu SET parent_id=30,sort_order=IF(id=303,30,40) WHERE id IN(303,304) AND tenant_id=0")
    op.execute("UPDATE sys_menu SET is_deleted=1 WHERE id IN(70,310) AND tenant_id=0")
    op.execute("UPDATE sys_role_menu SET is_deleted=1 WHERE menu_id IN(70,310) AND tenant_id=0")
    op.execute("INSERT INTO sys_menu(id,parent_id,name,path,icon,kind,sort_order,visible,status) VALUES(313,30,'资源管理','/resources','boxes',2,45,1,1)")
    op.execute("INSERT INTO sys_role_menu(id,role_id,menu_id) VALUES(4130041,4,313)")


def downgrade():
    raise RuntimeError("角色授权变更需通过前向迁移恢复")
