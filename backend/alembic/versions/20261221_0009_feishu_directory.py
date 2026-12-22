"""飞书组织目录保留部门层级，上下级关系不隐含数据权限"""

import sqlalchemy as sa
from alembic import op

revision = "20261221_0009"
down_revision = "20261221_0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("auth_department", sa.Column("parent_id", sa.BigInteger, nullable=False,
        server_default="0", comment="上级部门ID，0=顶层或上级不可见"))
    op.add_column("auth_feishu_department", sa.Column("parent_open_department_id", sa.String(300),
        nullable=False, server_default="", comment="飞书上级部门标识，空值=尚未同步层级"))


def downgrade() -> None:
    raise RuntimeError("组织目录层级包含业务资料，不自动删除回退")
