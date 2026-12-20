"""员工部门与内置角色迁移，冻结结构；仅回填身份关系，不修改已有密码"""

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
auth_department = sa.Table(
    "auth_department", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="部门ID"),
    sa.Column("name", sa.String(300), nullable=False, server_default="", comment="部门名称，最多100字符"),
    sa.Column("status", sa.Integer, nullable=False, server_default="1", comment="状态：0=停用/1=启用"),
    *audit_columns(),
    comment="认证服务共享部门目录，按tenant_id隔离，不按owner隔离",
)
sa.Index("uq_auth_department_name", auth_department.c.tenant_id, auth_department.c.name,
         unique=True, mysql_length={"name": 100})

auth_role = sa.Table(
    "auth_role", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0",
              comment="角色：1=员工/2=部门负责人/3=资源管理员/4=平台管理员/5=审计员"),
    sa.Column("name", sa.String(300), nullable=False, server_default="", comment="内置角色名称"),
    *audit_columns(),
    comment="认证服务共享内置角色，动作由版本化策略定义，不接受前端自定义权限",
)

auth_user_role = sa.Table(
    "auth_user_role", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="用户角色关系ID"),
    sa.Column("user_id", sa.BigInteger, nullable=False, server_default="0", comment="员工ID"),
    sa.Column("role_id", sa.BigInteger, nullable=False, server_default="0", comment="内置角色ID"),
    *audit_columns(),
    sa.UniqueConstraint("tenant_id", "user_id", "role_id", name="uq_auth_user_role"),
    sa.ForeignKeyConstraint(["user_id"], ["platform_user.id"], name="fk_auth_user_role_user"),
    sa.ForeignKeyConstraint(["role_id"], ["auth_role.id"], name="fk_auth_user_role_role"),
    comment="共享身份授权关系，变更历史记入auth_audit",
)

auth_managed_department = sa.Table(
    "auth_managed_department", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="部门管理范围关系ID"),
    sa.Column("user_id", sa.BigInteger, nullable=False, server_default="0", comment="负责人ID"),
    sa.Column("department_id", sa.BigInteger, nullable=False, server_default="0", comment="明确授权的部门ID，不隐含下级部门"),
    *audit_columns(),
    sa.UniqueConstraint("tenant_id", "user_id", "department_id", name="uq_auth_managed_department"),
    sa.ForeignKeyConstraint(["user_id"], ["platform_user.id"], name="fk_auth_managed_department_user"),
    sa.ForeignKeyConstraint(["department_id"], ["auth_department.id"], name="fk_auth_managed_department_dept"),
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


revision = "20261220_0003"
down_revision = "20261220_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("platform_user", sa.Column("department_id", sa.BigInteger, nullable=False,
                                           server_default="0", comment="当前部门ID，0=未分配"))
    op.create_index("idx_platform_user_department", "platform_user", ["tenant_id", "department_id", "is_deleted"])
    metadata.create_all(bind=op.get_bind(), tables=[
        auth_department, auth_role, auth_user_role, auth_managed_department, auth_audit,
    ], checkfirst=False)
    op.bulk_insert(auth_role, [
        {"id": 1, "name": "员工"}, {"id": 2, "name": "部门负责人"}, {"id": 3, "name": "AI资源管理员"},
        {"id": 4, "name": "平台管理员"}, {"id": 5, "name": "审计员"},
    ])
    op.execute(sa.text("""
        INSERT INTO auth_user_role (id, user_id, role_id, create_user_name, modify_user_name)
        SELECT ROW_NUMBER() OVER (ORDER BY id), id, 1, 'migration', 'migration'
        FROM platform_user WHERE tenant_id = 0 AND is_deleted = 0
    """))
    op.execute(sa.text("""
        INSERT INTO auth_user_role (id, user_id, role_id, create_user_name, modify_user_name)
        SELECT (SELECT COUNT(*) FROM platform_user) + ROW_NUMBER() OVER (ORDER BY id),
               id, 4, 'migration', 'migration'
        FROM platform_user WHERE tenant_id = 0 AND is_deleted = 0 AND admin = 1
    """))


def downgrade() -> None:
    raise RuntimeError("身份授权迁移不支持自动回退；请备份后制定保留角色、审计与会话撤销记录的恢复方案")
