"""新增员工主账号与本地凭据，冻结本版本表结构"""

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


platform_user = sa.Table(
    "platform_user", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="稳定员工ID"),
    sa.Column("username", sa.String(300), nullable=False, server_default="", comment="本地账号，小写ASCII，最多64字符"),
    sa.Column("display_name", sa.String(300), nullable=False, server_default="", comment="员工显示名称"),
    sa.Column("status", sa.Integer, nullable=False, server_default="0", comment="账号状态：0=停用/1=启用"),
    sa.Column("admin", sa.Integer, nullable=False, server_default="0", comment="本地账号管理员：0=否/1=是，后续迁移至角色"),
    *audit_columns(),
    comment="平台员工共享身份，由认证服务维护，不按业务owner隔离",
)
sa.Index("uq_platform_user_username", platform_user.c.username, unique=True, mysql_length=64)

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
    sa.ForeignKeyConstraint(["user_id"], ["platform_user.id"], name="fk_local_credential_user"),
    comment="本地登录凭据，由认证服务维护，与第三方身份绑定分离",
)


revision = "20261220_0002"
down_revision = "20261220_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    metadata.create_all(bind=op.get_bind(), checkfirst=False)


def downgrade() -> None:
    local_credential.drop(bind=op.get_bind(), checkfirst=False)
    platform_user.drop(bind=op.get_bind(), checkfirst=False)
