"""飞书为唯一登录及组织来源，保留旧员工、凭据和业务历史"""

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


platform_user = sa.Table("platform_user", metadata, sa.Column("id", sa.BigInteger, primary_key=True))
auth_department = sa.Table("auth_department", metadata, sa.Column("id", sa.BigInteger, primary_key=True))

feishu_identity = sa.Table(
    "auth_feishu_identity", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="身份关联ID"),
    sa.Column("user_id", sa.BigInteger, nullable=False, server_default="0", comment="中台稳定员工ID"),
    sa.Column("app_id", sa.String(300), nullable=False, server_default="", comment="飞书应用ID"),
    sa.Column("tenant_key", sa.String(300), nullable=False, server_default="", comment="飞书企业标识"),
    sa.Column("open_id", sa.String(300), nullable=False, server_default="", comment="应用内员工标识，按原值区分大小写"),
    sa.Column("status", sa.Integer, nullable=False, server_default="1", comment="关联状态：0=停用/1=启用"),
    *audit_columns(),
    sa.ForeignKeyConstraint(["user_id"], ["platform_user.id"], name="fk_feishu_identity_user"),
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
    *audit_columns(),
    sa.ForeignKeyConstraint(["department_id"], ["auth_department.id"], name="fk_feishu_department_local"),
    comment="飞书部门到中台部门映射，允许同名部门",
)
sa.Index("uq_feishu_department_subject", feishu_department.c.tenant_key, feishu_department.c.open_department_id,
         unique=True, mysql_length={"tenant_key": 80, "open_department_id": 80})
sa.UniqueConstraint(feishu_department.c.department_id, name="uq_feishu_department_local")


revision = "20261221_0008"
down_revision = "20261221_0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("platform_user", sa.Column("session_version", sa.BigInteger, nullable=False,
        server_default="1", comment="统一会话版本，权限或部门变化后递增"))
    op.drop_index("uq_auth_department_name", table_name="auth_department")
    connection = op.get_bind()
    feishu_identity.create(connection)
    feishu_department.create(connection)
    # 外部身份必须按原值匹配，不能继承数据库不区分大小写的默认比较规则
    for table, columns in {
        "auth_feishu_identity": ["app_id", "tenant_key", "open_id"],
        "auth_feishu_department": ["tenant_key", "open_department_id"],
    }.items():
        for column in columns:
            op.execute(sa.text(f"ALTER TABLE {table} MODIFY {column} VARCHAR(300) "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL DEFAULT '' COMMENT '飞书外部标识，区分大小写'"))
    op.execute("UPDATE fd_system_role_permission SET is_deleted=1 WHERE tenant_id=0 AND permission IN ('user:manage','department:manage')")


def downgrade() -> None:
    raise RuntimeError("飞书身份关联及统一会话版本包含业务历史，不支持自动删除回退")
