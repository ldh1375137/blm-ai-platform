"""按系统、基础配置、财务和业务运行四类前缀统一表名"""

from alembic import op
import sqlalchemy as sa

revision = "20261223_0020"
down_revision = "20261223_0019"
branch_labels = None
depends_on = None

# 仅调整物理表名，保留字段、数据、索引及约束名
TABLE_RENAMES = {
    "platform_user": "sys_user",
    "local_credential": "sys_user_credential",
    "auth_department": "sys_department",
    "auth_role": "sys_role",
    "auth_user_role": "sys_user_role",
    "auth_user_department": "sys_user_department",
    "auth_managed_department": "sys_user_managed_department",
    "auth_feishu_identity": "sys_feishu_identity",
    "auth_feishu_department": "sys_feishu_department",
    "auth_audit": "sys_audit",
    "fd_system_menu": "sys_menu",
    "fd_system_role_menu": "sys_role_menu",
    "fd_system_role_permission": "sys_role_permission",
    "fd_system_dict_type": "sys_dict_type",
    "fd_system_dict_item": "sys_dict_item",
    "fd_mcp_business_scope": "sys_user_business_binding",
    "od_model_usage_attempt": "fn_model_usage_attempt",
    "ex_model_config_audit": "sys_model_config_audit",
    "ex_model_access_audit": "sys_model_access_audit",
    "od_mcp_audit": "sys_mcp_audit",
}


def rename_tables(mapping: dict[str, str]) -> None:
    """使用单条MySQL改名语句，停服执行且表级权限由独立授权脚本迁移"""
    connection = op.get_bind()
    tables = set(sa.inspect(connection).get_table_names())
    if set(mapping.values()) <= tables and not set(mapping) & tables:
        return
    if not set(mapping) <= tables or set(mapping.values()) & tables:
        raise RuntimeError("表名状态与迁移不一致，停止迁移，请核对备份与迁移版本")
    pairs = ", ".join(f"`{old}` TO `{new}`" for old, new in mapping.items())
    op.execute(sa.text("RENAME TABLE " + pairs))


def upgrade() -> None:
    rename_tables(TABLE_RENAMES)


def downgrade() -> None:
    rename_tables({new: old for old, new in TABLE_RENAMES.items()})
