"""系统共享配置按tenant_id隔离，不按业务货主隔离"""

import sqlalchemy as sa
from blm_ai_platform.auth_service.models import metadata, audit_columns


def identity():
    return sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="记录ID")


def column(name, kind, comment, default="0"):
    return sa.Column(name, kind, nullable=False, server_default=default, comment=comment)


system_menu = sa.Table(
    "sys_menu", metadata, identity(),
    column("parent_id", sa.BigInteger, "父菜单ID"),
    column("name", sa.String(300), "菜单名称", ""),
    column("path", sa.String(300), "路由地址", ""),
    column("icon", sa.String(300), "菜单图标", ""),
    column("kind", sa.Integer, "菜单类型：1=目录/2=页面", "1"),
    column("sort_order", sa.Integer, "显示顺序"),
    column("visible", sa.Integer, "可见：0=隐藏/1=显示", "1"),
    column("status", sa.Integer, "状态：0=停用/1=启用", "1"),
    *audit_columns(), comment="菜单表",
)
sa.Index("idx_system_menu_parent", system_menu.c.tenant_id, system_menu.c.parent_id, system_menu.c.sort_order)
operation_resource = sa.Table(
    "sys_operation_resource", metadata, identity(),
    column("code", sa.String(100), "权限标识", ""),
    column("name", sa.String(100), "资源名称", ""),
    column("menu_id", sa.BigInteger, "所属菜单ID"),
    column("remark", sa.String(500), "说明", ""),
    column("builtin", sa.Integer, "内置：0=否/1=是"),
    column("status", sa.Integer, "状态：0=停用/1=启用", "1"),
    *audit_columns(),
    sa.UniqueConstraint("tenant_id", "code", name="uq_operation_code"),
    comment="操作资源表",
)

role_menu = sa.Table(
    "sys_role_menu", metadata, identity(), column("role_id", sa.BigInteger, "角色ID"),
    column("menu_id", sa.BigInteger, "菜单ID"), *audit_columns(),
    sa.UniqueConstraint("tenant_id", "role_id", "menu_id", name="uq_system_role_menu"),
    comment="角色菜单表",
)
role_permission = sa.Table(
    "sys_role_permission", metadata, identity(), column("role_id", sa.BigInteger, "角色ID"),
    column("permission", sa.String(300), "权限编码", ""), *audit_columns(),
    comment="角色权限表",
)
sa.Index("uq_system_role_permission", role_permission.c.tenant_id, role_permission.c.role_id,
         role_permission.c.permission, unique=True, mysql_length={"permission": 100})
dict_type = sa.Table(
    "sys_dict_type", metadata, identity(), column("code", sa.String(300), "字典编码", ""),
    column("name", sa.String(300), "字典名称", ""), column("status", sa.Integer, "状态：0=停用/1=启用", "1"),
    column("remark", sa.String(1000), "备注", ""), *audit_columns(), comment="字典类型表",
)
sa.Index("uq_system_dict_type_code", dict_type.c.tenant_id, dict_type.c.code, unique=True, mysql_length={"code": 64})
dict_item = sa.Table(
    "sys_dict_item", metadata, identity(), column("type_id", sa.BigInteger, "字典类型ID"),
    column("label", sa.String(300), "字典项名称", ""), column("value", sa.Integer, "字典值"),
    column("sort_order", sa.Integer, "显示顺序"), column("status", sa.Integer, "状态：0=停用/1=启用", "1"),
    column("remark", sa.String(1000), "备注", ""), *audit_columns(),
    sa.UniqueConstraint("tenant_id", "type_id", "value", name="uq_system_dict_item_value"),
    comment="字典数据表",
)
