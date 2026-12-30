"""员工业务授权凭据"""

from alembic import op
import sqlalchemy as sa

revision = "20261230_0040"
down_revision = "20261230_0039"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("sys_user_business_credential",
        sa.Column("user_id", sa.BigInteger, primary_key=True, autoincrement=False, comment="中台用户ID"),
        sa.Column("business_user_id", sa.BigInteger, nullable=False, comment="业务用户ID"),
        sa.Column("binding_version", sa.BigInteger, nullable=False, comment="绑定版本"),
        sa.Column("source_digest", sa.String(64), nullable=False, comment="业务数据源摘要"),
        sa.Column("credential_ciphertext", sa.Text, nullable=True, comment="加密登录凭据"),
        sa.Column("auto_renew", sa.Boolean, nullable=False, comment="自动续期"),
        sa.Column("status", sa.String(16), nullable=False, comment="状态 active正常 retry重试 paused暂停"),
        sa.Column("last_renew_time", sa.DateTime, nullable=True, comment="最近自动续期时间UTC"),
        sa.Column("next_renew_time", sa.DateTime, nullable=False, comment="下次续期时间UTC"),
        sa.Column("last_used_time", sa.DateTime, nullable=False, comment="最近使用时间UTC"),
        sa.Column("expires_at", sa.DateTime, nullable=False, comment="授权到期时间UTC"),
        sa.Column("failure_count", sa.Integer, nullable=False, server_default="0", comment="失败次数"),
        sa.Column("failure_reason", sa.String(80), nullable=False, server_default="", comment="失败原因"),
        sa.Column("lock_version", sa.BigInteger, nullable=False, server_default="1", comment="版本号"),
        comment="员工业务授权凭据表")
    op.create_index("ix_business_renew_due", "sys_user_business_credential", ["auto_renew", "next_renew_time"])


def downgrade():
    op.drop_table("sys_user_business_credential")
