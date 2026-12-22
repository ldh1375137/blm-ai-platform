"""保存共享员工全部部门关系，不改变主部门权限，不建立物理外键"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import DATETIME

revision = "20261222_0011"
down_revision = "20261221_0010"
branch_labels = None
depends_on = None
metadata = sa.MetaData()


def audit_columns() -> list[sa.Column]:
    """共享员工部门表沿用身份目录审计字段，当前单公司 tenant_id 固定为 0"""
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


def upgrade() -> None:
    auth_user_department.create(op.get_bind())
    # 只回填现有有效主部门，多部门资料由再次同步飞书补齐
    op.execute("""INSERT INTO auth_user_department (id,user_id,department_id,tenant_id)
        SELECT pu.id,pu.id,pu.department_id,pu.tenant_id FROM platform_user pu
        JOIN auth_department ad ON ad.id=pu.department_id AND ad.tenant_id=pu.tenant_id AND ad.is_deleted=0
        WHERE pu.is_deleted=0 AND pu.department_id<>0""")


def downgrade() -> None:
    raise RuntimeError("员工多部门关系包含组织资料，不自动删除回退")
