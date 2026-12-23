"""模型发布版本保存系统提示词；旧版本不注入，不改已有授权或预算"""

import sqlalchemy as sa
from alembic import op

revision = "20261222_0014"
down_revision = "20261222_0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("fd_model_route", sa.Column(
        "system_prompt", sa.Text, nullable=True, comment="系统提示词快照，发布后不可修改；空为不注入"))


def downgrade() -> None:
    raise RuntimeError("系统提示词版本不可自动降级，请先完成数据备份及回滚评估")
