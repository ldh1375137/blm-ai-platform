"""系统共享配置按tenant_id隔离，不按业务货主隔离"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import DATETIME

metadata = sa.MetaData()


def audit_columns() -> list[sa.Column]:
    """两张平台共享身份表使用同一组审计字段，当前单公司 tenant_id 固定为 0"""
    return [
        sa.Column("tenant_id", sa.BigInteger, nullable=False, server_default="0", comment="租户ID，当前单公司"),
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
        sa.Column("lock_version", sa.BigInteger, nullable=False, server_default="0", comment="版本号"),
        sa.Column("modify_time_stamp", DATETIME(fsp=6), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)"), comment="内部更新时间UTC"),
    ]


def identity():
    return sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="记录ID")


def column(name, kind, comment, default="0"):
    return sa.Column(name, kind, nullable=False, server_default=default, comment=comment)


system_menu = sa.Table(
    "fd_system_menu", metadata, identity(),
    column("parent_id", sa.BigInteger, "父菜单ID，0为根目录"),
    column("name", sa.String(300), "菜单名称", ""),
    column("path", sa.String(300), "已实现的前端路由，目录为空", ""),
    column("icon", sa.String(300), "白名单图标标识", ""),
    column("kind", sa.Integer, "菜单类型：1=目录/2=页面", "1"),
    column("sort_order", sa.Integer, "同级显示顺序"),
    column("visible", sa.Integer, "可见：0=隐藏/1=显示", "1"),
    column("status", sa.Integer, "状态：0=停用/1=启用", "1"),
    *audit_columns(), comment="公司共享导航树，仅绑定已实现路由，不执行动态组件或脚本",
)
sa.Index("idx_system_menu_parent", system_menu.c.tenant_id, system_menu.c.parent_id, system_menu.c.sort_order)
role_menu = sa.Table(
    "fd_system_role_menu", metadata, identity(), column("role_id", sa.BigInteger, "角色ID"),
    column("menu_id", sa.BigInteger, "菜单ID"), *audit_columns(),
    sa.UniqueConstraint("tenant_id", "role_id", "menu_id", name="uq_system_role_menu"),
    comment="共享角色菜单授权，逻辑删除后可重新启用，不代表业务操作授权",
)
role_permission = sa.Table(
    "fd_system_role_permission", metadata, identity(), column("role_id", sa.BigInteger, "角色ID"),
    column("permission", sa.String(300), "已实现的服务端操作权限码", ""), *audit_columns(),
    comment="共享角色操作授权，不接收任意权限码，平台管理操作保留内置管理员边界",
)
sa.Index("uq_system_role_permission", role_permission.c.tenant_id, role_permission.c.role_id,
         role_permission.c.permission, unique=True, mysql_length={"permission": 100})
dict_type = sa.Table(
    "fd_system_dict_type", metadata, identity(), column("code", sa.String(300), "字典编码", ""),
    column("name", sa.String(300), "字典名称", ""), column("status", sa.Integer, "状态：0=停用/1=启用", "1"),
    column("remark", sa.String(1000), "备注", ""), *audit_columns(), comment="公司共享字典类型，不覆盖后端固定状态机",
)
sa.Index("uq_system_dict_type_code", dict_type.c.tenant_id, dict_type.c.code, unique=True, mysql_length={"code": 64})
dict_item = sa.Table(
    "fd_system_dict_item", metadata, identity(), column("type_id", sa.BigInteger, "字典类型ID"),
    column("label", sa.String(300), "字典项名称", ""), column("value", sa.Integer, "字典项数字值，0保留未设置"),
    column("sort_order", sa.Integer, "显示顺序"), column("status", sa.Integer, "状态：0=停用/1=启用", "1"),
    column("remark", sa.String(1000), "备注", ""), *audit_columns(),
    sa.UniqueConstraint("tenant_id", "type_id", "value", name="uq_system_dict_item_value"),
    comment="公司共享字典选项，整数值稳定且不能原地修改，停用项保留历史含义",
)


revision = "20261221_0007"
down_revision = "20261221_0006"
branch_labels = None
depends_on = None

MENUS = [(10, 0, '工作空间', '', 'dashboard', 1, 10), (20, 0, '资源管理', '', 'boxes', 1, 20), (30, 0, '系统管理', '', 'settings', 1, 30), (40, 0, '个人中心', '', 'users', 1, 40), (101, 10, '工作台', '/', 'dashboard', 2, 10), (102, 10, '模型目录', '/model-catalog', 'boxes', 2, 20), (103, 10, '我的申请', '/applications', 'clipboard', 2, 30), (104, 10, '用量记录', '/usage', 'activity', 2, 40), (201, 20, '模型接入', '/models', 'boxes', 2, 10), (202, 20, '模型发布', '/model-publishing', 'boxes', 2, 20), (203, 20, '使用审批', '/approvals', 'clipboard', 2, 30), (204, 20, '预算费率', '/invocation-settings', 'settings', 2, 40), (205, 20, '工具技能', '/tools', 'settings', 2, 50), (301, 30, '用户管理', '/accounts', 'users', 2, 10), (302, 30, '部门管理', '/organization', 'building', 2, 20), (303, 30, '角色管理', '/roles', 'shield', 2, 30), (304, 30, '菜单管理', '/menus', 'menu', 2, 40), (305, 30, '字典管理', '/dictionaries', 'book', 2, 50), (306, 30, '操作审计', '/identity-audits', 'audit', 2, 60), (307, 30, '服务监控', '/services', 'activity', 2, 70), (401, 40, '访问密钥', '/api-keys', 'key', 2, 10), (402, 40, '账号安全', '/security', 'shield', 2, 20)]
ROUTE_PERMISSIONS = {'/': '', '/model-catalog': '', '/applications': '', '/usage': '', '/api-keys': '', '/security': '', '/tools': '', '/models': 'model:manage', '/approvals': 'model:manage', '/model-publishing': 'model:manage', '/invocation-settings': 'model:manage', '/accounts': 'user:read', '/organization': 'department:read', '/roles': 'system:role:manage', '/menus': 'system:menu:manage', '/dictionaries': 'system:dict:manage', '/identity-audits': 'audit:read', '/services': 'model:manage'}
ROLE_PERMISSIONS = {1: ['user:read', 'department:read'], 2: ['user:read', 'department:read'], 3: ['user:read', 'department:read'], 4: ['user:read', 'department:read', 'audit:read', 'user:manage', 'department:manage', 'role:assign', 'model:manage', 'system:role:manage', 'system:menu:manage', 'system:dict:manage'], 5: ['user:read', 'department:read', 'audit:read']}


def upgrade() -> None:
    op.add_column("auth_role", column("code", sa.String(300), "角色唯一编码", ""))
    op.add_column("auth_role", column("status", sa.Integer, "角色状态：0=停用/1=启用", "1"))
    op.add_column("auth_role", column("remark", sa.String(1000), "角色说明", ""))
    connection = op.get_bind()
    codes = {1: "employee", 2: "department_manager", 3: "resource_manager", 4: "platform_admin", 5: "auditor"}
    for role_id, code in codes.items():
        connection.execute(sa.text("UPDATE auth_role SET code=:code WHERE id=:id AND tenant_id=0"), {"id": role_id, "code": code})
    op.create_index("uq_auth_role_code", "auth_role", ["tenant_id", "code"], unique=True, mysql_length={"code": 64})
    metadata.create_all(connection)
    connection.execute(system_menu.insert(), [dict(id=i, parent_id=parent, name=name, path=path, icon=icon, kind=kind, sort_order=order) for i,parent,name,path,icon,kind,order in MENUS])
    sequence = 10000
    for role_id, permissions in ROLE_PERMISSIONS.items():
        for permission in permissions:
            sequence += 1
            connection.execute(role_permission.insert().values(id=sequence, role_id=role_id, permission=permission))
        for menu_id, _, _, path, _, kind, _ in MENUS:
            if kind == 2 and (not ROUTE_PERMISSIONS[path] or ROUTE_PERMISSIONS[path] in permissions):
                sequence += 1
                connection.execute(role_menu.insert().values(id=sequence, role_id=role_id, menu_id=menu_id))
    connection.execute(dict_type.insert(), [dict(id=1, code="ai_usage_scene", name="AI使用场景", remark="可扩展业务选项，不改变模型使用权限"), dict(id=2, code="sys_notice_level", name="通知等级", remark="配置字典示例，业务页面需明确接入后使用")])
    for type_id, labels in [(1, ["文档辅助", "代码辅助", "业务问答"]), (2, ["普通", "重要", "紧急"])]:
        for value, label in enumerate(labels, 1):
            connection.execute(dict_item.insert().values(id=type_id*100+value, type_id=type_id, label=label, value=value, sort_order=value*10))


def downgrade() -> None:
    raise RuntimeError("系统配置包含真实角色与菜单授权，不支持自动删除回退")
