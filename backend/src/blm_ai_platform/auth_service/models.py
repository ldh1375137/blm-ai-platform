"""认证服务持有员工主账号和独立本地凭据，不按登录来源重复建人"""

import secrets

import sqlalchemy as sa
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.ext.asyncio import AsyncSession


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


platform_user = sa.Table(
    "platform_user", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="稳定员工ID"),
    sa.Column("username", sa.String(300), nullable=False, server_default="", comment="本地账号，小写ASCII，最多64字符"),
    sa.Column("display_name", sa.String(300), nullable=False, server_default="", comment="员工显示名称"),
    sa.Column("status", sa.Integer, nullable=False, server_default="0", comment="账号状态：0=停用/1=启用/2=飞书未激活"),
    sa.Column("admin", sa.Integer, nullable=False, server_default="0", comment="本地账号管理员：0=否/1=是，后续迁移至角色"),
    sa.Column("department_id", sa.BigInteger, nullable=False, server_default="0", comment="当前部门ID，0=未分配"),
    sa.Column("session_version", sa.BigInteger, nullable=False, server_default="1", comment="统一会话版本，权限或部门变化后递增"),
    *audit_columns(),
    comment="平台员工共享身份，由认证服务维护，不按业务owner隔离",
)
sa.Index("uq_platform_user_username", platform_user.c.username, unique=True, mysql_length=64)
sa.Index("idx_platform_user_department", platform_user.c.tenant_id, platform_user.c.department_id,
         platform_user.c.is_deleted)

local_credential = sa.Table(
    "local_credential", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="本地凭据ID"),
    sa.Column("user_id", sa.BigInteger, nullable=False, server_default="0", comment="稳定员工ID"),
    sa.Column("password_hash", sa.String(300), nullable=False, server_default="", comment="Argon2id PHC摘要，禁止返回客户端"),
    sa.Column("status", sa.Integer, nullable=False, server_default="0", comment="本地凭据状态：0=停用/1=启用"),
    sa.Column("session_version", sa.BigInteger, nullable=False, server_default="1", comment="改密或重置后递增使旧会话失效"),
    sa.Column("password_changed_at", sa.DateTime, nullable=False,
              server_default=sa.text("CURRENT_TIMESTAMP"), comment="密码修改时间UTC"),
    *audit_columns(),
    sa.UniqueConstraint("user_id", name="uq_local_credential_user"),
    comment="本地登录凭据，由认证服务维护，与第三方身份绑定分离",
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
    "auth_department", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="部门ID"),
    sa.Column("name", sa.String(300), nullable=False, server_default="", comment="部门名称，最多100字符"),
    sa.Column("status", sa.Integer, nullable=False, server_default="1", comment="状态：0=停用/1=启用"),
    sa.Column("parent_id", sa.BigInteger, nullable=False, server_default="0", comment="上级部门ID，0=顶层或上级不可见"),
    *audit_columns(),
    comment="认证服务共享部门目录，按tenant_id隔离，不按owner隔离",
)

feishu_identity = sa.Table(
    "auth_feishu_identity", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="身份关联ID"),
    sa.Column("user_id", sa.BigInteger, nullable=False, server_default="0", comment="中台稳定员工ID"),
    sa.Column("app_id", sa.String(300), nullable=False, server_default="", comment="飞书应用ID"),
    sa.Column("tenant_key", sa.String(300), nullable=False, server_default="", comment="飞书企业标识"),
    sa.Column("open_id", sa.String(300), nullable=False, server_default="", comment="应用内员工标识，按原值区分大小写"),
    sa.Column("status", sa.Integer, nullable=False, server_default="1", comment="关联状态：0=停用/1=启用"),
    *audit_columns(),
    comment="国内飞书员工与中台身份关联，不保存飞书令牌或密码",
)
sa.Index("uq_feishu_identity_subject", feishu_identity.c.app_id, feishu_identity.c.tenant_key,
         feishu_identity.c.open_id, unique=True, mysql_length={"app_id": 80, "tenant_key": 80, "open_id": 80})
sa.UniqueConstraint(feishu_identity.c.user_id, name="uq_feishu_identity_user")

feishu_department = sa.Table(
    "auth_feishu_department", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="部门关联ID"),
    sa.Column("department_id", sa.BigInteger, nullable=False, server_default="0", comment="中台部门ID"),
    sa.Column("tenant_key", sa.String(300), nullable=False, server_default="", comment="飞书企业标识"),
    sa.Column("open_department_id", sa.String(300), nullable=False, server_default="", comment="飞书部门标识，按原值区分大小写"),
    sa.Column("parent_open_department_id", sa.String(300), nullable=False, server_default="", comment="飞书上级部门标识，空值=尚未同步层级"),
    *audit_columns(),
    comment="飞书部门到中台部门映射，允许同名部门",
)
sa.Index("uq_feishu_department_subject", feishu_department.c.tenant_key, feishu_department.c.open_department_id,
         unique=True, mysql_length={"tenant_key": 80, "open_department_id": 80})
sa.UniqueConstraint(feishu_department.c.department_id, name="uq_feishu_department_local")

auth_user_department = sa.Table(
    "auth_user_department", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="员工部门关系ID"),
    sa.Column("user_id", sa.BigInteger, nullable=False, server_default="0", comment="中台稳定员工ID"),
    sa.Column("department_id", sa.BigInteger, nullable=False, server_default="0", comment="所属部门ID"),
    *audit_columns(),
    sa.UniqueConstraint("tenant_id", "user_id", "department_id", name="uq_auth_user_department"),
    comment="共享员工部门目录，不授予部门数据权限，无物理外键",
)
sa.Index("idx_auth_user_department_dept", auth_user_department.c.tenant_id,
         auth_user_department.c.department_id, auth_user_department.c.is_deleted)

auth_role = sa.Table(
    "auth_role", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0",
              comment="角色ID，1至5为内置角色，其余为自定义角色"),
    sa.Column("name", sa.String(300), nullable=False, server_default="", comment="内置角色名称"),
    sa.Column("code", sa.String(300), nullable=False, server_default="", comment="角色唯一编码"),
    sa.Column("status", sa.Integer, nullable=False, server_default="1", comment="角色状态：0=停用/1=启用"),
    sa.Column("remark", sa.String(1000), nullable=False, server_default="", comment="角色说明"),
    *audit_columns(),
    comment="公司共享角色，操作权限从已实现动作中配置，数据范围保留内置角色边界",
)
sa.Index("uq_auth_role_code", auth_role.c.tenant_id, auth_role.c.code, unique=True, mysql_length={"code": 64})

auth_user_role = sa.Table(
    "auth_user_role", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="用户角色关系ID"),
    sa.Column("user_id", sa.BigInteger, nullable=False, server_default="0", comment="员工ID"),
    sa.Column("role_id", sa.BigInteger, nullable=False, server_default="0", comment="内置角色ID"),
    *audit_columns(),
    sa.UniqueConstraint("tenant_id", "user_id", "role_id", name="uq_auth_user_role"),
    sa.Index("fk_auth_user_role_user", "user_id"),
    sa.Index("fk_auth_user_role_role", "role_id"),
    comment="共享身份授权关系，变更历史记入auth_audit",
)

auth_managed_department = sa.Table(
    "auth_managed_department", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="部门管理范围关系ID"),
    sa.Column("user_id", sa.BigInteger, nullable=False, server_default="0", comment="负责人ID"),
    sa.Column("department_id", sa.BigInteger, nullable=False, server_default="0", comment="明确授权的部门ID，不隐含下级部门"),
    *audit_columns(),
    sa.UniqueConstraint("tenant_id", "user_id", "department_id", name="uq_auth_managed_department"),
    sa.Index("fk_auth_managed_department_user", "user_id"),
    sa.Index("fk_auth_managed_department_dept", "department_id"),
    comment="共享身份部门范围，不因负责人本人的部门归属自动扩大权限",
)

auth_audit = sa.Table(
    "auth_audit", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="身份管理审计ID"),
    sa.Column("action", sa.String(300), nullable=False, server_default="", comment="服务端操作码"),
    sa.Column("target_id", sa.BigInteger, nullable=False, server_default="0", comment="被操作对象ID"),
    sa.Column("request_id", sa.String(300), nullable=False, server_default="", comment="请求追踪ID"),
    sa.Column("details", sa.JSON, nullable=True, comment="状态和角色等变更，不保存密码或会话令牌"),
    *audit_columns(),
    comment="身份管理共享审计，tenant_id隔离；运行账号仅追加和查询，不删除历史",
)
sa.Index("idx_auth_audit_target", auth_audit.c.tenant_id, auth_audit.c.target_id, auth_audit.c.create_date)
