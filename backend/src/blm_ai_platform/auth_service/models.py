"""认证服务持有员工主账号和独立本地凭据，不按登录来源重复建人"""

import secrets

import sqlalchemy as sa
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.ext.asyncio import AsyncSession


metadata = sa.MetaData()


def audit_columns() -> list[sa.Column]:
    """两张平台共享身份表使用同一组审计字段，当前单公司 tenant_id 固定为 0"""
    return [
        sa.Column("tenant_id", sa.BigInteger, nullable=False, server_default="0", comment="租户ID"),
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
                  server_default=sa.text("CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)"), comment="更新时间UTC"),
    ]


platform_user = sa.Table(
    "sys_user", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="员工ID"),
    sa.Column("username", sa.String(300), nullable=False, server_default="", comment="账号"),
    sa.Column("display_name", sa.String(300), nullable=False, server_default="", comment="姓名"),
    sa.Column("status", sa.Integer, nullable=False, server_default="0", comment="账号状态：0=停用/1=启用/2=飞书未激活"),
    sa.Column("admin", sa.Integer, nullable=False, server_default="0", comment="管理员：0=否/1=是"),
    sa.Column("department_id", sa.BigInteger, nullable=False, server_default="0", comment="部门ID"),
    sa.Column("session_version", sa.BigInteger, nullable=False, server_default="1", comment="会话版本"),
    sa.Column("user_type", sa.Integer, nullable=False, server_default="1", comment="用户类型：1=自然人/2=系统账号"),
    sa.Column("responsible_user_id", sa.BigInteger, nullable=False, server_default="0", comment="负责人ID"),
    *audit_columns(),
    comment="用户表",
)
sa.Index("uq_platform_user_username", platform_user.c.username, unique=True, mysql_length=64)
sa.Index("idx_platform_user_department", platform_user.c.tenant_id, platform_user.c.department_id,
         platform_user.c.is_deleted)

local_credential = sa.Table(
    "sys_user_credential", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="本地凭据ID"),
    sa.Column("user_id", sa.BigInteger, nullable=False, server_default="0", comment="员工ID"),
    sa.Column("password_hash", sa.String(300), nullable=False, server_default="", comment="密码摘要"),
    sa.Column("status", sa.Integer, nullable=False, server_default="0", comment="本地凭据状态：0=停用/1=启用"),
    sa.Column("session_version", sa.BigInteger, nullable=False, server_default="1", comment="凭据会话版本"),
    sa.Column("password_changed_at", sa.DateTime, nullable=False,
              server_default=sa.text("CURRENT_TIMESTAMP"), comment="密码修改时间UTC"),
    *audit_columns(),
    sa.UniqueConstraint("user_id", name="uq_local_credential_user"),
    comment="用户凭据表",
)


async def insert_local_account(
    session: AsyncSession, username: str, display_name: str, password_hash: str,
    *, admin: bool = False, actor_id: int = 0, actor_name: str = "",
) -> int:
    """在调用方事务内创建主账号及本地凭据，ID 使用随机正63位整数"""
    user_id = secrets.randbelow(2**63 - 1) + 1
    audit = {"create_user_id": actor_id, "create_user_name": actor_name,
             "modify_user_id": actor_id, "modify_user_name": actor_name}
    await session.execute(platform_user.insert().values(
        id=user_id, username=username, display_name=display_name, status=1, admin=int(admin), **audit,
    ))
    await session.execute(local_credential.insert().values(
        id=secrets.randbelow(2**63 - 1) + 1, user_id=user_id, password_hash=password_hash, status=1, **audit,
    ))
    for role_id in ([1, 4] if admin else [1]):
        await session.execute(auth_user_role.insert().values(
            id=secrets.randbelow(2**63 - 1) + 1, user_id=user_id, role_id=role_id, **audit,
        ))
    return user_id


auth_department = sa.Table(
    "sys_department", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="部门ID"),
    sa.Column("name", sa.String(300), nullable=False, server_default="", comment="部门名称"),
    sa.Column("status", sa.Integer, nullable=False, server_default="1", comment="状态：0=停用/1=启用"),
    sa.Column("parent_id", sa.BigInteger, nullable=False, server_default="0", comment="上级部门ID"),
    *audit_columns(),
    comment="部门表",
)

feishu_identity = sa.Table(
    "sys_feishu_identity", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="身份关联ID"),
    sa.Column("user_id", sa.BigInteger, nullable=False, server_default="0", comment="员工ID"),
    sa.Column("app_id", sa.String(300), nullable=False, server_default="", comment="飞书应用ID"),
    sa.Column("tenant_key", sa.String(300), nullable=False, server_default="", comment="飞书企业标识"),
    sa.Column("open_id", sa.String(300), nullable=False, server_default="", comment="飞书用户标识"),
    sa.Column("status", sa.Integer, nullable=False, server_default="1", comment="关联状态：0=停用/1=启用"),
    *audit_columns(),
    comment="飞书用户关联表",
)
sa.Index("uq_feishu_identity_subject", feishu_identity.c.app_id, feishu_identity.c.tenant_key,
         feishu_identity.c.open_id, unique=True, mysql_length={"app_id": 80, "tenant_key": 80, "open_id": 80})
sa.UniqueConstraint(feishu_identity.c.user_id, name="uq_feishu_identity_user")

feishu_department = sa.Table(
    "sys_feishu_department", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="部门关联ID"),
    sa.Column("department_id", sa.BigInteger, nullable=False, server_default="0", comment="中台部门ID"),
    sa.Column("tenant_key", sa.String(300), nullable=False, server_default="", comment="飞书企业标识"),
    sa.Column("open_department_id", sa.String(300), nullable=False, server_default="", comment="飞书部门标识"),
    sa.Column("parent_open_department_id", sa.String(300), nullable=False, server_default="", comment="飞书上级部门标识"),
    *audit_columns(),
    comment="飞书部门关联表",
)
sa.Index("uq_feishu_department_subject", feishu_department.c.tenant_key, feishu_department.c.open_department_id,
         unique=True, mysql_length={"tenant_key": 80, "open_department_id": 80})
sa.UniqueConstraint(feishu_department.c.department_id, name="uq_feishu_department_local")

auth_user_department = sa.Table(
    "sys_user_department", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="员工部门关系ID"),
    sa.Column("user_id", sa.BigInteger, nullable=False, server_default="0", comment="员工ID"),
    sa.Column("department_id", sa.BigInteger, nullable=False, server_default="0", comment="所属部门ID"),
    *audit_columns(),
    sa.UniqueConstraint("tenant_id", "user_id", "department_id", name="uq_auth_user_department"),
    comment="用户部门表",
)
sa.Index("idx_auth_user_department_dept", auth_user_department.c.tenant_id,
         auth_user_department.c.department_id, auth_user_department.c.is_deleted)

auth_role = sa.Table(
    "sys_role", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0",
              comment="角色ID"),
    sa.Column("name", sa.String(300), nullable=False, server_default="", comment="角色名称"),
    sa.Column("code", sa.String(300), nullable=False, server_default="", comment="角色唯一编码"),
    sa.Column("status", sa.Integer, nullable=False, server_default="1", comment="角色状态：0=停用/1=启用"),
    sa.Column("remark", sa.String(1000), nullable=False, server_default="", comment="角色说明"),
    *audit_columns(),
    comment="角色表",
)
sa.Index("uq_auth_role_code", auth_role.c.tenant_id, auth_role.c.code, unique=True, mysql_length={"code": 64})

auth_user_role = sa.Table(
    "sys_user_role", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="用户角色关系ID"),
    sa.Column("user_id", sa.BigInteger, nullable=False, server_default="0", comment="员工ID"),
    sa.Column("role_id", sa.BigInteger, nullable=False, server_default="0", comment="角色ID"),
    sa.Column("valid_until", sa.DateTime, nullable=False, server_default=sa.text("'2999-01-01 00:00:00'"), comment="角色授权有效期UTC"),
    sa.Column("delegation_id", sa.BigInteger, nullable=False, server_default="0", comment="委派ID"),
    sa.Column("approval_id",sa.BigInteger,nullable=False,server_default="0",comment="审批来源ID"),
    *audit_columns(),
    sa.UniqueConstraint("tenant_id", "user_id", "role_id", "approval_id", name="uq_auth_user_role"),
    sa.Index("fk_auth_user_role_user", "user_id"),
    sa.Index("fk_auth_user_role_role", "role_id"),
    comment="用户角色表",
)

auth_managed_department = sa.Table(
    "sys_user_managed_department", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="部门管理范围关系ID"),
    sa.Column("user_id", sa.BigInteger, nullable=False, server_default="0", comment="负责人ID"),
    sa.Column("department_id", sa.BigInteger, nullable=False, server_default="0", comment="管理部门ID"),
    *audit_columns(),
    sa.UniqueConstraint("tenant_id", "user_id", "department_id", name="uq_auth_managed_department"),
    sa.Index("fk_auth_managed_department_user", "user_id"),
    sa.Index("fk_auth_managed_department_dept", "department_id"),
    comment="用户管理部门表",
)

auth_audit = sa.Table(
    "sys_audit", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="身份管理审计ID"),
    sa.Column("action", sa.String(300), nullable=False, server_default="", comment="操作编码"),
    sa.Column("target_id", sa.BigInteger, nullable=False, server_default="0", comment="对象ID"),
    sa.Column("request_id", sa.String(300), nullable=False, server_default="", comment="请求追踪ID"),
    sa.Column("details", sa.JSON, nullable=True, comment="变更详情"),
    *audit_columns(),
    comment="身份管理审计表",
)
sa.Index("idx_auth_audit_target", auth_audit.c.tenant_id, auth_audit.c.target_id, auth_audit.c.create_date)
