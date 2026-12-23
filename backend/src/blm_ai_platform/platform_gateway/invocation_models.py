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
    column("primary_key_id", sa.BigInteger, "当前个人Key ID，记录ID为稳定员工ID"),
    *audit_columns(), comment="平台个人Key唯一指针，按员工加锁，与认证账号分开持有",
)
virtual_key = sa.Table(
    "fd_virtual_key", metadata, identity(),
    column("user_id", sa.BigInteger, "员工ID"),
    column("public_id", sa.String(300), "非秘密定位ID，32位小写十六进制", ""),
    column("secret_digest", sa.String(300), "完整个人Key的SHA256摘要，不存明文", ""),
    sa.Column("secret_ciphertext", sa.Text, nullable=True, comment="加密个人Key；旧Key无密文须轮换后才能再次查看"),
    column("status", sa.Integer, "状态：1=有效/2=撤销", "1"),
    column("valid_until", sa.DateTime, "有效期UTC", sa.text("'1970-01-01 00:00:00'")),
    *audit_columns(), comment="个人模型调用凭据，仅允许models:invoke，不授予管理权限",
)
sa.Index("uq_fd_virtual_key_public", virtual_key.c.tenant_id, virtual_key.c.public_id,
         unique=True, mysql_length={"public_id": 32})
key_command = sa.Table(
    "od_virtual_key_command", metadata, identity(),
    column("user_id", sa.BigInteger, "员工ID"),
    column("request_key", sa.String(300), "命令幂等键，规范UUID", ""),
    column("key_id", sa.BigInteger, "本命令产生的Key ID"),
    sa.Column("payload", sa.JSON, nullable=True, comment="命令参数，不含秘密"),
    *audit_columns(), comment="Key领取轮换幂等记录，重试不再次返回明文",
)
sa.Index("uq_od_virtual_key_command", key_command.c.tenant_id, key_command.c.user_id,
         key_command.c.request_key, unique=True, mysql_length={"request_key": 36})
price_rule = sa.Table(
    "fn_model_price_rule", metadata, identity(),
    column("route_id", sa.BigInteger, "绑定的不可变路由ID"),
    column("currency", sa.Integer, "币种：1=CNY/2=USD"),
    column("input_per_million", sa.Numeric(24, 6), "每百万输入Token估算成本，含缓存保守口径", "0.000000"),
    column("output_per_million", sa.Numeric(24, 6), "每百万输出Token估算成本", "0.000000"),
    column("reserve_per_call", sa.Numeric(24, 6), "管理员确认的单次保守预占金额，不宣称严格费用上界", "0.000000"),
    column("max_output_tokens", sa.Integer, "本路由员工调用最大输出Token数"),
    column("status", sa.Integer, "状态：0=停用/1=启用"),
    column("source", sa.String(1000), "费率及单次预占依据", ""),
    *audit_columns(), comment="路由当前估算费率，调用时冻结价格版本及费率快照",
)
sa.UniqueConstraint(price_rule.c.tenant_id, price_rule.c.route_id, name="uq_fn_model_price_rule_route")
subject_budget = sa.Table(
    "fn_model_subject_budget", metadata, identity(),
    column("scope", sa.Integer, "预算层级：2=部门/3=员工"),
    column("subject_id", sa.BigInteger, "部门ID或员工ID"),
    column("currency", sa.Integer, "币种：1=CNY/2=USD"),
    column("monthly_limit", sa.Numeric(24, 6), "跨模型自然月金额上限", "0.000000"),
    column("status", sa.Integer, "状态：0=停用/1=启用"),
    *audit_columns(), comment="管理员显式配置部门和员工共享预算，缺失时拒绝新增调用",
)
sa.UniqueConstraint(subject_budget.c.tenant_id, subject_budget.c.scope, subject_budget.c.subject_id,
                    subject_budget.c.currency, name="uq_fn_model_subject_budget")
quota_bucket = sa.Table(
    "fn_model_quota_bucket", metadata, identity(),
    column("scope", sa.Integer, "层级：1=公司/2=部门/3=员工/4=员工逻辑模型"),
    column("subject_id", sa.BigInteger, "公司为0，部门为部门ID，其余为员工ID"),
    column("product_id", sa.BigInteger, "仅层级4保存稳定逻辑模型ID，其余为0"),
    column("currency", sa.Integer, "币种：1=CNY/2=USD"),
    column("period_start", sa.DateTime, "上海自然月起点UTC", sa.text("'1970-01-01 00:00:00'")),
    column("used_amount", sa.Numeric(24, 6), "已结算估算成本", "0.000000"),
    column("reserved_amount", sa.Numeric(24, 6), "进行中及待核对预占，失败不自动退款", "0.000000"),
    *audit_columns(), comment="同一成本的四层约束视图，不相加为总成本；不随Key或授权轮换清零",
)
sa.UniqueConstraint(quota_bucket.c.tenant_id, quota_bucket.c.scope, quota_bucket.c.subject_id,
                    quota_bucket.c.product_id, quota_bucket.c.currency, quota_bucket.c.period_start,
                    name="uq_fn_model_quota_bucket")
usage_attempt = sa.Table(
    "od_model_usage_attempt", metadata, identity(),
    column("user_id", sa.BigInteger, "员工ID"),
    column("department_id", sa.BigInteger, "调用发起时部门快照"),
    column("key_id", sa.BigInteger, "调用使用的Key ID"),
    column("product_id", sa.BigInteger, "逻辑模型ID"),
    column("grant_id", sa.BigInteger, "本次授权ID"),
    column("route_id", sa.BigInteger, "固定授权路由ID"),
    column("request_key", sa.String(300), "客户端必须提供的Idempotency-Key UUID", ""),
    column("payload_digest", sa.String(300), "规范化请求摘要，不保存提示词或回答", ""),
    column("request_id", sa.String(300), "请求追踪标识", ""),
    column("status", sa.Integer, "1=待核对或进行中/2=已结算/3=人工核对完成", "1"),
    column("currency", sa.Integer, "币种：1=CNY/2=USD"),
    column("period_start", sa.DateTime, "绑定发起账期UTC", sa.text("'1970-01-01 00:00:00'")),
    column("reserved_amount", sa.Numeric(24, 6), "原始预占金额", "0.000000"),
    column("cost_amount", sa.Numeric(24, 6), "结算估算成本或人工核对金额", "0.000000"),
    column("source_currency", sa.Integer, "厂商计价币种：1=CNY/2=USD"),
    column("source_reserved_amount", sa.Numeric(24, 6), "厂商币种原始冻结估算金额", "0.000000"),
    column("source_cost_amount", sa.Numeric(24, 6), "厂商币种原始结算金额", "0.000000"),
    column("prompt_tokens", sa.BigInteger, "厂商实际输入Token"),
    column("completion_tokens", sa.BigInteger, "厂商实际输出Token"),
    column("error_code", sa.String(300), "受控错误码，不保存上游正文", ""),
    sa.Column("price_snapshot", sa.JSON, nullable=True, comment="价格版本及计价口径快照"),
    sa.Column("bucket_ids", sa.JSON, nullable=True, comment="本次四层预算桶ID，按固定层级顺序"),
    *audit_columns(), comment="单次调用权威记录；每条只结算一次，不存聊天正文、厂商Key或个人Key",
)
sa.Index("uq_od_model_usage_request", usage_attempt.c.tenant_id, usage_attempt.c.user_id,
         usage_attempt.c.request_key, unique=True, mysql_length={"request_key": 36})
sa.Index("idx_od_model_usage_user", usage_attempt.c.tenant_id, usage_attempt.c.user_id, usage_attempt.c.create_date)

budget_currency = sa.Table(
    "fn_model_budget_currency", metadata, identity(),
    column("currency", sa.Integer, "统一预算币种：1=CNY/2=USD"),
    column("usd_cny", sa.Numeric(24, 6), "1USD折合CNY金额，0表示未配置", "0.000000"),
    column("source", sa.String(1000), "管理员配置的汇率依据", ""),
    *audit_columns(), comment="单公司统一预算币种及手工汇率；调用时保存快照",
)
