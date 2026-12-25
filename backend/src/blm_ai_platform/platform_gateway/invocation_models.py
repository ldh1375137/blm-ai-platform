"""平台凭据及公司共享计量数据；员工ID和部门ID是隔离主体，不使用仓储owner字段"""

import sqlalchemy as sa

from blm_ai_platform.platform_gateway.models import audit_columns


metadata = sa.MetaData()


def column(name, kind, comment, default="0"):
    return sa.Column(name, kind, nullable=False, server_default=default, comment=comment)


def identity():
    return sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="记录ID")


key_account = sa.Table(
    "fd_virtual_key_account", metadata, identity(),
    column("primary_key_id", sa.BigInteger, "当前密钥ID"),
    *audit_columns(), comment="用户密钥关联表",
)
virtual_key = sa.Table(
    "fd_virtual_key", metadata, identity(),
    column("user_id", sa.BigInteger, "员工ID"),
    column("app_id",sa.BigInteger,"应用ID"),
    column("key_type",sa.Integer,"用途：1=模型/2=AI运行","1"),
    sa.Column("allowed_models",sa.JSON,nullable=True,comment="允许模型编码"),
    sa.Column("allowed_resources",sa.JSON,nullable=True,comment="允许非模型资源"),
    column("access_group_id",sa.BigInteger,"访问组ID"),
    column("budget_subject_id",sa.BigInteger,"密钥预算主体ID"),
    column("public_id", sa.String(300), "密钥公开标识", ""),
    column("secret_digest", sa.String(300), "密钥摘要", ""),
    sa.Column("secret_ciphertext", sa.Text, nullable=True, comment="密钥密文"),
    column("status", sa.Integer, "状态：1=有效/2=撤销", "1"),
    column("valid_until", sa.DateTime, "有效期UTC", sa.text("'1970-01-01 00:00:00'")),
    *audit_columns(), comment="个人密钥表",
)
sa.Index("uq_fd_virtual_key_public", virtual_key.c.tenant_id, virtual_key.c.public_id,
         unique=True, mysql_length={"public_id": 32})
key_command = sa.Table(
    "od_virtual_key_command", metadata, identity(),
    column("user_id", sa.BigInteger, "员工ID"),
    column("request_key", sa.String(300), "操作幂等键", ""),
    column("key_id", sa.BigInteger, "密钥ID"),
    sa.Column("payload", sa.JSON, nullable=True, comment="操作参数"),
    *audit_columns(), comment="密钥操作记录表",
)
sa.Index("uq_od_virtual_key_command", key_command.c.tenant_id, key_command.c.user_id,
         key_command.c.request_key, unique=True, mysql_length={"request_key": 36})
price_rule = sa.Table(
    "fn_model_price_rule", metadata, identity(),
    column("route_id", sa.BigInteger, "路由ID"),
    column("currency", sa.Integer, "币种：1=CNY/2=USD"),
    column("input_per_million", sa.Numeric(24, 6), "每百万输入Token费率", "0.000000"),
    column("output_per_million", sa.Numeric(24, 6), "每百万输出Token费率", "0.000000"),
    column("reserve_per_call", sa.Numeric(24, 6), "单次预占金额", "0.000000"),
    column("max_output_tokens", sa.Integer, "输出Token上限"),
    column("status", sa.Integer, "状态：0=停用/1=启用"),
    column("source", sa.String(1000), "费率及单次预占依据", ""),
    *audit_columns(), comment="模型费率表",
)
sa.UniqueConstraint(price_rule.c.tenant_id, price_rule.c.route_id, name="uq_fn_model_price_rule_route")
subject_budget = sa.Table(
    "fn_model_subject_budget", metadata, identity(),
    column("scope", sa.Integer, "预算层级：2=部门/3=员工/5=应用"),
    column("subject_id", sa.BigInteger, "部门ID或员工ID"),
    column("currency", sa.Integer, "币种：1=CNY/2=USD"),
    column("monthly_limit", sa.Numeric(24, 6), "月度预算上限", "0.000000"),
    column("status", sa.Integer, "状态：0=停用/1=启用"),
    *audit_columns(), comment="部门员工预算表",
)
sa.UniqueConstraint(subject_budget.c.tenant_id, subject_budget.c.scope, subject_budget.c.subject_id,
                    subject_budget.c.currency, name="uq_fn_model_subject_budget")
quota_bucket = sa.Table(
    "fn_model_quota_bucket", metadata, identity(),
    column("scope", sa.Integer, "层级：1=公司/2=部门/3=员工/4=员工模型/5=应用/6=密钥"),
    column("subject_id", sa.BigInteger, "主体ID"),
    column("product_id", sa.BigInteger, "逻辑模型ID"),
    column("currency", sa.Integer, "币种：1=CNY/2=USD"),
    column("period_start", sa.DateTime, "账期开始时间UTC", sa.text("'1970-01-01 00:00:00'")),
    column("used_amount", sa.Numeric(24, 6), "已结算估算成本", "0.000000"),
    column("reserved_amount", sa.Numeric(24, 6), "预占金额", "0.000000"),
    *audit_columns(), comment="预算用量表",
)
sa.UniqueConstraint(quota_bucket.c.tenant_id, quota_bucket.c.scope, quota_bucket.c.subject_id,
                    quota_bucket.c.product_id, quota_bucket.c.currency, quota_bucket.c.period_start,
                    name="uq_fn_model_quota_bucket")
usage_attempt = sa.Table(
    "fn_model_usage_attempt", metadata, identity(),
    column("app_id",sa.BigInteger,"应用ID"),
    column("initiator_user_id",sa.BigInteger,"发起人ID"),
    column("execution_user_id",sa.BigInteger,"执行主体ID"),
    column("user_id", sa.BigInteger, "员工ID"),
    column("department_id", sa.BigInteger, "部门ID快照"),
    column("key_id", sa.BigInteger, "密钥ID"),
    column("product_id", sa.BigInteger, "逻辑模型ID"),
    column("grant_id", sa.BigInteger, "授权ID"),
    column("route_id", sa.BigInteger, "路由ID"),
    column("request_key", sa.String(300), "调用幂等键", ""),
    column("payload_digest", sa.String(300), "请求摘要", ""),
    column("request_id", sa.String(300), "请求追踪ID", ""),
    column("status", sa.Integer, "状态：1=进行中或待核对/2=已结算/3=人工核对完成", "1"),
    column("currency", sa.Integer, "币种：1=CNY/2=USD"),
    column("period_start", sa.DateTime, "账期开始时间UTC", sa.text("'1970-01-01 00:00:00'")),
    column("reserved_amount", sa.Numeric(24, 6), "原始预占金额", "0.000000"),
    column("cost_amount", sa.Numeric(24, 6), "结算金额", "0.000000"),
    column("source_currency", sa.Integer, "厂商计价币种：1=CNY/2=USD"),
    column("source_reserved_amount", sa.Numeric(24, 6), "原币预占金额", "0.000000"),
    column("source_cost_amount", sa.Numeric(24, 6), "原币结算金额", "0.000000"),
    column("prompt_tokens", sa.BigInteger, "输入Token数"),
    column("completion_tokens", sa.BigInteger, "输出Token数"),
    column("error_code", sa.String(300), "错误码", ""),
    sa.Column("price_snapshot", sa.JSON, nullable=True, comment="费率快照"),
    sa.Column("bucket_ids", sa.JSON, nullable=True, comment="预算用量ID列表"),
    *audit_columns(), comment="模型调用计费表",
)
sa.Index("uq_od_model_usage_request", usage_attempt.c.tenant_id, usage_attempt.c.user_id,
         usage_attempt.c.request_key, unique=True, mysql_length={"request_key": 36})
sa.Index("idx_od_model_usage_user", usage_attempt.c.tenant_id, usage_attempt.c.user_id, usage_attempt.c.create_date)

budget_currency = sa.Table(
    "fn_model_budget_currency", metadata, identity(),
    column("currency", sa.Integer, "统一预算币种：1=CNY/2=USD"),
    column("usd_cny", sa.Numeric(24, 6), "美元兑人民币汇率", "0.000000"),
    column("source", sa.String(1000), "汇率依据", ""),
    *audit_columns(), comment="预算币种表",
)
