"""平台模型发布、申请审批与授权；公司级数据按租户隔离，不使用仓储 owner 字段"""

import sqlalchemy as sa

from blm_ai_platform.platform_gateway.models import audit_columns


metadata = sa.MetaData()

model_product = sa.Table(
    "fd_model_product", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="逻辑模型ID"),
    sa.Column("code", sa.String(300), nullable=False, server_default="", comment="模型编码"),
    sa.Column("name", sa.String(300), nullable=False, server_default="", comment="逻辑模型名称"),
    sa.Column("published_route_id", sa.BigInteger, nullable=False, server_default="0", comment="当前发布路由ID"),
    sa.Column("status", sa.Integer, nullable=False, server_default="0", comment="状态：0=停用/1=发布"),
    *audit_columns(), comment="逻辑模型表",
)
sa.Index("uq_fd_model_product_code", model_product.c.tenant_id, model_product.c.code,
         unique=True, mysql_length={"code": 64})

model_route = sa.Table(
    "fd_model_route", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="路由ID"),
    sa.Column("product_id", sa.BigInteger, nullable=False, server_default="0", comment="逻辑模型ID"),
    sa.Column("version", sa.Integer, nullable=False, server_default="0", comment="发布版本"),
    sa.Column("resource_id", sa.BigInteger, nullable=False, server_default="0", comment="主部署资源ID"),
    sa.Column("provider_id", sa.BigInteger, nullable=False, server_default="0", comment="厂商ID快照"),
    sa.Column("provider_code", sa.String(300), nullable=False, server_default="", comment="厂商编码快照"),
    sa.Column("model_code", sa.String(300), nullable=False, server_default="", comment="真实型号快照"),
    sa.Column("base_url", sa.String(300), nullable=False, server_default="", comment="服务地址快照"),
    sa.Column("data_policy", sa.Text, nullable=True, comment="数据使用范围"),
    sa.Column("system_prompt", sa.Text, nullable=True, comment="系统提示词快照"),
    sa.Column("fallback_snapshot", sa.JSON, nullable=True, comment="备用部署快照"),
    *audit_columns(),
    sa.UniqueConstraint("tenant_id", "product_id", "version", name="uq_fd_model_route_version"),
    sa.Index("fk_fd_model_route_product", "product_id"),
    comment="模型路由表",
)

company_budget = sa.Table(
    "fn_model_company_budget", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="公司预算规则ID"),
    sa.Column("currency", sa.Integer, nullable=False, server_default="0", comment="平台币种：0=未设置/1=CNY/2=USD"),
    sa.Column("monthly_limit", sa.Numeric(24, 6), nullable=False, server_default="0.000000", comment="月度预算上限"),
    sa.Column("status", sa.Integer, nullable=False, server_default="0", comment="状态：0=停用/1=启用"),
    *audit_columns(),
    sa.UniqueConstraint("tenant_id", "currency", name="uq_fn_model_company_budget_currency"),
    comment="公司预算表",
)

model_application = sa.Table(
    "od_model_application", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="使用申请ID"),
    sa.Column("applicant_id", sa.BigInteger, nullable=False, server_default="0", comment="申请人ID"),
    sa.Column("applicant_name", sa.String(300), nullable=False, server_default="", comment="申请人姓名快照"),
    sa.Column("department_id", sa.BigInteger, nullable=False, server_default="0", comment="部门ID快照"),
    sa.Column("product_id", sa.BigInteger, nullable=False, server_default="0", comment="逻辑模型ID"),
    sa.Column("route_id", sa.BigInteger, nullable=False, server_default="0", comment="路由ID"),
    sa.Column("requested_monthly_budget", sa.Numeric(24, 6), nullable=False, server_default="0.000000", comment="申请月度金额上限"),
    sa.Column("currency", sa.Integer, nullable=False, server_default="0", comment="平台币种：0=未设置/1=CNY/2=USD"),
    sa.Column("reason", sa.Text, nullable=True, comment="模型使用用途"),
    sa.Column("estimated_usage", sa.Text, nullable=True, comment="预计使用量"),
    sa.Column("valid_until", sa.DateTime, nullable=False, server_default=sa.text("'1970-01-01 00:00:00'"), comment="申请有效期终点UTC"),
    sa.Column("status", sa.Integer, nullable=False, server_default="1", comment="申请状态：1=待审批/2=通过/3=驳回/4=撤回"),
    sa.Column("pending_slot", sa.BigInteger, nullable=False, server_default="0", comment="待审批槽：0=占用/申请ID=释放"),
    sa.Column("request_key", sa.String(300), nullable=False, server_default="", comment="提交幂等键"),
    *audit_columns(),
    sa.UniqueConstraint("tenant_id", "applicant_id", "product_id", "pending_slot", name="uq_od_model_application_pending"),
    sa.Index("fk_od_model_application_route", "route_id"),
    comment="模型使用申请表",
)
sa.Index("uq_od_model_application_request", model_application.c.tenant_id, model_application.c.applicant_id,
         model_application.c.request_key, unique=True, mysql_length={"request_key": 36})
sa.Index("idx_od_model_application_applicant", model_application.c.tenant_id,
         model_application.c.applicant_id, model_application.c.create_date)
sa.Index("idx_od_model_application_status", model_application.c.tenant_id,
         model_application.c.status, model_application.c.create_date)

model_decision = sa.Table(
    "od_model_approval_decision", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="审批记录ID"),
    sa.Column("application_id", sa.BigInteger, nullable=False, server_default="0", comment="使用申请ID"),
    sa.Column("decision", sa.Integer, nullable=False, server_default="0", comment="决定：0=未设置/2=通过/3=驳回"),
    sa.Column("request_key", sa.String(300), nullable=False, server_default="", comment="审批幂等键"),
    sa.Column("payload", sa.JSON, nullable=True, comment="审批参数快照"),
    sa.Column("reason", sa.Text, nullable=True, comment="审批意见"),
    *audit_columns(),
    sa.UniqueConstraint("tenant_id", "application_id", name="uq_od_model_approval_application"),
    sa.Index("fk_od_model_approval_application", "application_id"),
    comment="模型审批记录表",
)
sa.Index("uq_od_model_approval_request", model_decision.c.tenant_id, model_decision.c.create_user_id,
         model_decision.c.request_key, unique=True, mysql_length={"request_key": 36})

model_grant = sa.Table(
    "fd_model_grant", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="员工授权ID"),
    sa.Column("application_id", sa.BigInteger, nullable=False, server_default="0", comment="申请ID"),
    sa.Column("user_id", sa.BigInteger, nullable=False, server_default="0", comment="员工ID"),
    sa.Column("product_id", sa.BigInteger, nullable=False, server_default="0", comment="逻辑模型ID"),
    sa.Column("route_id", sa.BigInteger, nullable=False, server_default="0", comment="路由ID"),
    sa.Column("valid_from", sa.DateTime, nullable=False, server_default=sa.text("'1970-01-01 00:00:00'"), comment="授权开始UTC"),
    sa.Column("valid_until", sa.DateTime, nullable=False, server_default=sa.text("'1970-01-01 00:00:00'"), comment="授权终点UTC"),
    sa.Column("status", sa.Integer, nullable=False, server_default="0", comment="授权状态：0=未设置/1=有效/2=已撤销"),
    sa.Column("revoke_reason", sa.Text, nullable=True, comment="撤销原因"),
    *audit_columns(),
    sa.UniqueConstraint("tenant_id", "application_id", name="uq_fd_model_grant_application"),
    sa.Index("fk_fd_model_grant_application", "application_id"),
    comment="模型授权表",
)
sa.Index("idx_fd_model_grant_user", model_grant.c.tenant_id, model_grant.c.user_id,
         model_grant.c.product_id, model_grant.c.status)

grant_budget = sa.Table(
    "fn_model_grant_budget", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="授权预算规则ID"),
    sa.Column("grant_id", sa.BigInteger, nullable=False, server_default="0", comment="授权ID"),
    sa.Column("currency", sa.Integer, nullable=False, server_default="0", comment="平台币种：0=未设置/1=CNY/2=USD"),
    sa.Column("monthly_limit", sa.Numeric(24, 6), nullable=False, server_default="0.000000", comment="月度预算上限"),
    *audit_columns(),
    sa.UniqueConstraint("tenant_id", "grant_id", name="uq_fn_model_grant_budget_grant"),
    sa.Index("fk_fn_model_grant_budget_grant", "grant_id"),
    comment="模型授权预算表",
)

access_audit = sa.Table(
    "sys_model_access_audit", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="模型使用管理审计ID"),
    sa.Column("action", sa.String(300), nullable=False, server_default="", comment="操作编码"),
    sa.Column("target_id", sa.BigInteger, nullable=False, server_default="0", comment="业务对象ID"),
    sa.Column("request_id", sa.String(300), nullable=False, server_default="", comment="请求追踪ID"),
    sa.Column("details", sa.JSON, nullable=True, comment="变更详情"),
    *audit_columns(), comment="模型使用审计表",
)
sa.Index("idx_ex_model_access_audit_time", access_audit.c.tenant_id, access_audit.c.create_date)
