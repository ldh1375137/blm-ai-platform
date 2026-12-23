"""固定发布版本的批准备用部署及费率，旧授权不增加发送范围"""

import secrets

import sqlalchemy as sa
from alembic import op

revision = "20261223_0016"
down_revision = "20261222_0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("fd_model_route", sa.Column("fallback_snapshot", sa.JSON, nullable=True,
        comment="批准的单个备用部署及费率快照；空为不降级"))
    connection = op.get_bind()
    for code, name in (("deepseek-flash", "DeepSeek Flash"), ("deepseek-v4-pro", "DeepSeek V4 Pro")):
        connection.execute(sa.text("INSERT INTO fd_model_resource "
            "(id,provider_id,model_code,name,status,context_window,catalog_source) "
            "SELECT :id,fmp.id,:code,:name,0,0,2 FROM fd_model_provider fmp "
            "WHERE fmp.tenant_id=0 AND fmp.is_deleted=0 AND fmp.code='deepseek' "
            "AND NOT EXISTS (SELECT 1 FROM fd_model_resource fmr "
            "WHERE fmr.tenant_id=0 AND fmr.provider_id=fmp.id AND fmr.model_code=:code)"),
            {"id": secrets.randbelow(2**63 - 1) + 1, "code": code, "name": name})


def downgrade() -> None:
    raise RuntimeError("主备版本及账本需保持可追溯，不自动删除批准快照")
