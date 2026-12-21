"""系统共享配置按tenant_id隔离，不按业务货主隔离"""

import sqlalchemy as sa
from blm_ai_platform.auth_service.models import metadata, audit_columns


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
