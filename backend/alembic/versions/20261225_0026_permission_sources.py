"""按审批来源隔离授权，回收单条来源不覆盖其他有效路径。"""
from alembic import op
import sqlalchemy as sa

revision="20261225_0026"
down_revision="20261225_0025"
branch_labels=None
depends_on=None


def upgrade():
    op.add_column("sys_user_role",sa.Column("approval_id",sa.BigInteger(),nullable=False,server_default="0",comment="审批来源ID"))
    op.drop_index("uq_auth_user_role",table_name="sys_user_role")
    op.create_index("uq_auth_user_role","sys_user_role",["tenant_id","user_id","role_id","approval_id"],unique=True)
    for table,fields in (("fd_user_permission",["tenant_id","user_id","permission","approval_id"]),
            ("fd_resource_access",["tenant_id","subject_type","subject_id","resource_type","resource_id","environment","action","approval_id"])):
        op.drop_index("uq_"+table,table_name=table)
        op.create_index("uq_"+table,table,fields,unique=True,mysql_length={v:192 if v=="permission" else 64 for v in fields if v in ("permission","resource_type","action")})


def downgrade():
    raise RuntimeError("多来源授权不能合并回旧唯一键；请协调备份回退")
