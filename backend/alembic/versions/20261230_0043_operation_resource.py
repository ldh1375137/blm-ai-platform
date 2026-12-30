"""系统操作资源"""
from alembic import op
import sqlalchemy as sa

revision = "20261230_0043"
down_revision = "20261230_0042"

RESOURCES = [
    (1, 'user:read', '查看用户', 301),
    (2, 'department:read', '查看部门', 302),
    (3, 'audit:read', '查看审计', 306),
    (4, 'role:assign', '分配角色', 301),
    (5, 'model:manage', '管理模型', 201),
    (6, 'system:role:manage', '管理角色', 303),
    (7, 'system:menu:manage', '管理菜单', 304),
    (8, 'system:dict:manage', '管理字典', 305),
    (9, 'business:identity:manage', '管理业务账号绑定', 301),
    (10, '*', '全局能力（高权限）', 303),
    (11, 'model:read', '查看模型配置', 201),
    (12, 'model:edit', '编辑模型配置', 201),
    (13, 'model:publish', '发布模型', 201),
    (14, 'budget:manage', '管理预算', 208),
    (15, 'cost:read', '查看费用', 204),
    (16, 'skill:read', '查看Skill', 209),
    (17, 'skill:edit', '编辑Skill', 209),
    (18, 'skill:publish', '发布Skill', 209),
    (19, 'skill:delete', '删除Skill', 209),
    (20, 'mcp:read', '查看MCP配置', 601),
    (21, 'mcp:edit', '编辑MCP配置', 601),
    (22, 'mcp:publish', '发布MCP工具', 601),
    (23, 'connector:read', '查看连接', 311),
    (24, 'connector:edit', '维护连接', 311),
    (25, 'credential:use', '使用凭据', 311),
    (26, 'credential:create', '新增凭据', 311),
    (27, 'credential:update', '更新凭据', 311),
    (28, 'credential:delete', '删除凭据', 311),
    (29, 'app:create', '创建应用', 312),
    (30, 'app:read', '查看应用', 312),
    (31, 'app:edit', '维护应用', 312),
    (32, 'key:manage', '管理密钥', 207),
    (33, 'log:metadata:read', '查看运行元数据', 603),
    (34, 'log:content:read', '查看运行正文', 603),
    (35, 'log:export', '导出日志', 603),
    (36, 'trace:config', '维护追踪配置', 307),
    (37, 'agent:create', 'agent / create', 107),
    (38, 'agent:read', 'agent / read', 107),
    (39, 'agent:edit', 'agent / edit', 107),
    (40, 'agent:run', 'agent / run', 1001),
    (41, 'agent:publish', 'agent / publish', 1002),
    (42, 'agent:approve', 'agent / approve', 1002),
    (43, 'flow:create', 'flow / create', 0),
    (44, 'flow:read', 'flow / read', 0),
    (45, 'flow:edit', 'flow / edit', 0),
    (46, 'flow:run', 'flow / run', 0),
    (47, 'flow:publish', 'flow / publish', 0),
    (48, 'flow:resume', 'flow / resume', 0),
    (49, 'flow:cancel', 'flow / cancel', 0),
    (50, 'kb:create', 'kb / create', 0),
    (51, 'kb:read', 'kb / read', 0),
    (52, 'kb:edit', 'kb / edit', 0),
    (53, 'kb:upload', 'kb / upload', 0),
    (54, 'kb:download', 'kb / download', 0),
    (55, 'system:resource:manage', '管理操作资源', 313),
    (56, 'model:invoke', '调用模型', 102),
]


def upgrade():
    op.execute("""CREATE TABLE sys_operation_resource (
    id BIGINT NOT NULL COMMENT '记录ID' DEFAULT '0',
    code VARCHAR(100) NOT NULL COMMENT '权限标识' DEFAULT '',
    name VARCHAR(100) NOT NULL COMMENT '资源名称' DEFAULT '',
    menu_id BIGINT NOT NULL COMMENT '所属菜单ID' DEFAULT '0',
    remark VARCHAR(500) NOT NULL COMMENT '说明' DEFAULT '',
    builtin INTEGER NOT NULL COMMENT '内置：0=否/1=是' DEFAULT '0',
    status INTEGER NOT NULL COMMENT '状态：0=停用/1=启用' DEFAULT '1',
    tenant_id BIGINT NOT NULL COMMENT '租户ID' DEFAULT '0',
    create_user_id BIGINT NOT NULL COMMENT '创建人ID' DEFAULT '0',
    create_date DATETIME NOT NULL COMMENT '创建时间UTC' DEFAULT CURRENT_TIMESTAMP,
    create_user_name VARCHAR(64) NOT NULL COMMENT '创建人' DEFAULT '',
    modify_user_id BIGINT NOT NULL COMMENT '修改人ID' DEFAULT '0',
    modify_date DATETIME NOT NULL COMMENT '修改时间UTC' DEFAULT CURRENT_TIMESTAMP,
    modify_user_name VARCHAR(64) NOT NULL COMMENT '修改人' DEFAULT '',
    delete_user_id BIGINT NOT NULL COMMENT '删除人ID' DEFAULT '0',
    delete_date DATETIME NOT NULL COMMENT '删除时间UTC' DEFAULT '1970-01-01 00:00:00',
    delete_user_name VARCHAR(64) NOT NULL COMMENT '删除人' DEFAULT '',
    is_deleted INTEGER NOT NULL COMMENT '是否删除：0=否/1=是' DEFAULT '0',
    lock_version BIGINT NOT NULL COMMENT '版本号' DEFAULT '0',
    modify_time_stamp DATETIME(6) NOT NULL COMMENT '更新时间UTC' DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (id),
    CONSTRAINT uq_operation_code UNIQUE (tenant_id, code)
)COMMENT='操作资源表'""")
    op.get_bind().execute(sa.text(
        "INSERT INTO sys_operation_resource(id,code,name,menu_id,builtin) VALUES(:id,:code,:name,:menu,1)"),
        [dict(id=i,code=code,name=name,menu=menu) for i,code,name,menu in RESOURCES])


def downgrade():
    raise RuntimeError("请通过前向迁移保留已配置的操作资源")
