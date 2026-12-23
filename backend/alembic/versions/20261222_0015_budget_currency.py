"""统一预算币种及汇率快照，旧账本保持原币原金额，不自动合并混合币种预算"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import DATETIME

revision = "20261222_0015"
down_revision = "20261222_0014"
branch_labels = None
depends_on = None


def audit_columns() -> list[sa.Column]:
    """公司共享配置按租户隔离，不按业务owner隔离"""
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
        sa.Column("lock_version", sa.BigInteger, nullable=False, server_default="0", comment="配置乐观锁版本"),
        sa.Column("modify_time_stamp", DATETIME(fsp=6), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)"), comment="内部更新时间UTC"),
    ]



def upgrade() -> None:
    connection = op.get_bind()
    currencies = set()
    for table in ("fn_model_company_budget", "fn_model_subject_budget", "fn_model_grant_budget",
                  "od_model_application", "fn_model_quota_bucket", "od_model_usage_attempt"):
        currencies.update(connection.execute(sa.text(
            f"SELECT DISTINCT currency FROM {table} WHERE is_deleted=0 AND tenant_id=0")).scalars())
    if currencies - {1, 2} or len(currencies) > 1:
        raise RuntimeError("已有混合币种预算或账本，须先制定迁移方案，不自动合并或折算历史金额")
    currency = next(iter(currencies), 1)
    op.create_table("fn_model_budget_currency",
        sa.Column("id", sa.BigInteger, primary_key=True, nullable=False, server_default="0", comment="统一币种配置ID"),
        sa.Column("currency", sa.Integer, nullable=False, server_default="0", comment="统一预算币种：1=CNY/2=USD"),
        sa.Column("usd_cny", sa.Numeric(24, 6), nullable=False, server_default="0.000000", comment="1USD折合CNY金额，0未配置"),
        sa.Column("source", sa.String(1000), nullable=False, server_default="", comment="管理员配置的汇率依据"),
        *audit_columns(), comment="统一预算币种与手工汇率配置")
    connection.execute(sa.text("INSERT INTO fn_model_budget_currency (id,currency) VALUES (1,:currency)"),
                       {"currency": currency})
    for name, kind, default, comment in (
        ("source_currency", sa.Integer, "0", "厂商原始币种：1=CNY/2=USD"),
        ("source_reserved_amount", sa.Numeric(24, 6), "0.000000", "厂商币种原始冻结估算金额"),
        ("source_cost_amount", sa.Numeric(24, 6), "0.000000", "厂商币种原始结算金额"),
    ):
        op.add_column("od_model_usage_attempt", sa.Column(name, kind, nullable=False,
            server_default=default, comment=comment))
    connection.execute(sa.text("UPDATE od_model_usage_attempt SET source_currency=currency, "
        "source_reserved_amount=reserved_amount,source_cost_amount=cost_amount"))


def downgrade() -> None:
    raise RuntimeError("汇率及账本快照不自动降级，请先备份并制定回滚方案")
