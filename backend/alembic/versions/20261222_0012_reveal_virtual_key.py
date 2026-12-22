"""为新领取的个人Key保存加密密文；旧Key摘要不能还原"""

import sqlalchemy as sa
from alembic import op

revision = "20261222_0012"
down_revision = "20261222_0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("fd_virtual_key", sa.Column("secret_ciphertext", sa.Text, nullable=True,
        comment="加密个人Key；旧Key无密文须轮换后才能再次查看"))


def downgrade() -> None:
    raise RuntimeError("个人Key密文涉及真实凭据，不支持自动删除回退")
