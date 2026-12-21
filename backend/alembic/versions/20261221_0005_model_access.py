"""冻结公司逻辑模型、申请审批、授权与预算规则，不初始化任何真实授权或预算"""

import sqlalchemy as sa

from alembic import op
from sqlalchemy.dialects.mysql import DATETIME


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



metadata = sa.MetaData()

model_product = sa.Table(
    "fd_model_product", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="逻辑模型ID"),
    sa.Column("code", sa.String(300), nullable=False, server_default="", comment="稳定逻辑模型编码，限64位小写ASCII"),
    sa.Column("name", sa.String(300), nullable=False, server_default="", comment="逻辑模型名称"),
    sa.Column("published_route_id", sa.BigInteger, nullable=False, server_default="0", comment="当前发布路由ID"),
    sa.Column("status", sa.Integer, nullable=False, server_default="0", comment="状态：0=停用/1=发布"),
    *audit_columns(), comment="公司共享逻辑模型，发布与员工授权分开管理",
)
sa.Index("uq_fd_model_product_code", model_product.c.tenant_id, model_product.c.code,
         unique=True, mysql_length={"code": 64})

model_route = sa.Table(
    "fd_model_route", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="不可变路由版本ID"),
    sa.Column("product_id", sa.BigInteger, nullable=False, server_default="0", comment="逻辑模型ID"),
    sa.Column("version", sa.Integer, nullable=False, server_default="0", comment="模型内递增发布版本"),
    sa.Column("resource_id", sa.BigInteger, nullable=False, server_default="0", comment="唯一主部署资源ID，本阶段无降级"),
    sa.Column("provider_id", sa.BigInteger, nullable=False, server_default="0", comment="厂商ID快照"),
    sa.Column("provider_code", sa.String(300), nullable=False, server_default="", comment="数据发送厂商代码快照"),
    sa.Column("model_code", sa.String(300), nullable=False, server_default="", comment="真实型号快照"),
    sa.Column("base_url", sa.String(300), nullable=False, server_default="", comment="经白名单校验的发送地址快照，不含凭据"),
    sa.Column("data_policy", sa.Text, nullable=True, comment="数据发送范围说明，发布后不可修改"),
    *audit_columns(),
    sa.UniqueConstraint("tenant_id", "product_id", "version", name="uq_fd_model_route_version"),
    sa.ForeignKeyConstraint(["product_id"], ["fd_model_product.id"], name="fk_fd_model_route_product"),
    comment="公司共享单主部署路由快照，不保存厂商密钥",
)

company_budget = sa.Table(
    "fn_model_company_budget", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="公司预算规则ID"),
    sa.Column("currency", sa.Integer, nullable=False, server_default="0", comment="平台币种：0=未设置/1=CNY/2=USD"),
    sa.Column("monthly_limit", sa.Numeric(24, 6), nullable=False, server_default="0.000000", comment="每自然月公司共享金额上限，非预分配余额"),
    sa.Column("status", sa.Integer, nullable=False, server_default="0", comment="状态：0=停用/1=启用"),
    *audit_columns(),
    sa.UniqueConstraint("tenant_id", "currency", name="uq_fn_model_company_budget_currency"),
    comment="公司共享月度预算规则，不代表已经实现用量预占与扣减",
)

model_application = sa.Table(
    "od_model_application", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="使用申请ID"),
    sa.Column("applicant_id", sa.BigInteger, nullable=False, server_default="0", comment="服务端绑定的员工ID"),
    sa.Column("applicant_name", sa.String(300), nullable=False, server_default="", comment="申请时员工显示名称快照"),
    sa.Column("department_id", sa.BigInteger, nullable=False, server_default="0", comment="申请时部门快照，不参与个人额度身份"),
    sa.Column("product_id", sa.BigInteger, nullable=False, server_default="0", comment="逻辑模型ID"),
    sa.Column("route_id", sa.BigInteger, nullable=False, server_default="0", comment="申请人已知悉的发布路由ID"),
    sa.Column("requested_monthly_budget", sa.Numeric(24, 6), nullable=False, server_default="0.000000", comment="申请月度金额上限"),
    sa.Column("currency", sa.Integer, nullable=False, server_default="0", comment="平台币种：0=未设置/1=CNY/2=USD"),
    sa.Column("reason", sa.Text, nullable=True, comment="模型使用用途"),
    sa.Column("estimated_usage", sa.Text, nullable=True, comment="预计使用量说明，不作为Token硬额度"),
    sa.Column("valid_until", sa.DateTime, nullable=False, server_default=sa.text("'1970-01-01 00:00:00'"), comment="申请有效期终点UTC"),
    sa.Column("status", sa.Integer, nullable=False, server_default="1", comment="申请状态：1=待审批/2=通过/3=驳回/4=撤回"),
    sa.Column("pending_slot", sa.BigInteger, nullable=False, server_default="0", comment="0=占用待审批槽；终态为本申请ID"),
    sa.Column("request_key", sa.String(300), nullable=False, server_default="", comment="提交幂等键，规范UUID"),
    *audit_columns(),
    sa.UniqueConstraint("tenant_id", "applicant_id", "product_id", "pending_slot", name="uq_od_model_application_pending"),
    sa.ForeignKeyConstraint(["route_id"], ["fd_model_route.id"], name="fk_od_model_application_route"),
    comment="员工模型使用申请，终态后不修改审批事实",
)
sa.Index("uq_od_model_application_request", model_application.c.tenant_id, model_application.c.applicant_id,
         model_application.c.request_key, unique=True, mysql_length={"request_key": 36})
sa.Index("idx_od_model_application_applicant", model_application.c.tenant_id,
         model_application.c.applicant_id, model_application.c.create_date)
sa.Index("idx_od_model_application_status", model_application.c.tenant_id,
         model_application.c.status, model_application.c.create_date)

model_decision = sa.Table(
    "od_model_approval_decision", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="唯一终态审批决定ID"),
    sa.Column("application_id", sa.BigInteger, nullable=False, server_default="0", comment="使用申请ID"),
    sa.Column("decision", sa.Integer, nullable=False, server_default="0", comment="决定：0=未设置/2=通过/3=驳回"),
    sa.Column("request_key", sa.String(300), nullable=False, server_default="", comment="审批幂等键，规范UUID"),
    sa.Column("payload", sa.JSON, nullable=True, comment="审批入参快照，用于同幂等键载荷一致性校验"),
    sa.Column("reason", sa.Text, nullable=True, comment="审批意见"),
    *audit_columns(),
    sa.UniqueConstraint("tenant_id", "application_id", name="uq_od_model_approval_application"),
    sa.ForeignKeyConstraint(["application_id"], ["od_model_application.id"], name="fk_od_model_approval_application"),
    comment="只追加的审批决定；授权撤销不覆盖审批事实",
)
sa.Index("uq_od_model_approval_request", model_decision.c.tenant_id, model_decision.c.create_user_id,
         model_decision.c.request_key, unique=True, mysql_length={"request_key": 36})

model_grant = sa.Table(
    "fd_model_grant", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="员工授权ID"),
    sa.Column("application_id", sa.BigInteger, nullable=False, server_default="0", comment="来源批准申请ID"),
    sa.Column("user_id", sa.BigInteger, nullable=False, server_default="0", comment="员工ID"),
    sa.Column("product_id", sa.BigInteger, nullable=False, server_default="0", comment="逻辑模型ID"),
    sa.Column("route_id", sa.BigInteger, nullable=False, server_default="0", comment="批准的不可变路由ID"),
    sa.Column("valid_from", sa.DateTime, nullable=False, server_default=sa.text("'1970-01-01 00:00:00'"), comment="授权开始UTC"),
    sa.Column("valid_until", sa.DateTime, nullable=False, server_default=sa.text("'1970-01-01 00:00:00'"), comment="授权终点UTC"),
    sa.Column("status", sa.Integer, nullable=False, server_default="0", comment="授权：0=未设置/1=有效/2=已撤销，过期动态计算"),
    sa.Column("revoke_reason", sa.Text, nullable=True, comment="撤权或续期替换原因"),
    *audit_columns(),
    sa.UniqueConstraint("tenant_id", "application_id", name="uq_fd_model_grant_application"),
    sa.ForeignKeyConstraint(["application_id"], ["od_model_application.id"], name="fk_fd_model_grant_application"),
    comment="员工模型授权版本，续期原子替换旧版本并保留历史",
)
sa.Index("idx_fd_model_grant_user", model_grant.c.tenant_id, model_grant.c.user_id,
         model_grant.c.product_id, model_grant.c.status)

grant_budget = sa.Table(
    "fn_model_grant_budget", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="授权预算规则ID"),
    sa.Column("grant_id", sa.BigInteger, nullable=False, server_default="0", comment="授权ID"),
    sa.Column("currency", sa.Integer, nullable=False, server_default="0", comment="平台币种：0=未设置/1=CNY/2=USD"),
    sa.Column("monthly_limit", sa.Numeric(24, 6), nullable=False, server_default="0.000000", comment="获批月度金额上限，不是可用余额"),
    *audit_columns(),
    sa.UniqueConstraint("tenant_id", "grant_id", name="uq_fn_model_grant_budget_grant"),
    sa.ForeignKeyConstraint(["grant_id"], ["fd_model_grant.id"], name="fk_fn_model_grant_budget_grant"),
    comment="审批同事务创建的个人授权预算规则，消耗账本后续接入",
)

access_audit = sa.Table(
    "ex_model_access_audit", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="模型使用管理审计ID"),
    sa.Column("action", sa.String(300), nullable=False, server_default="", comment="发布、申请、审批、预算或撤权操作"),
    sa.Column("target_id", sa.BigInteger, nullable=False, server_default="0", comment="业务对象ID"),
    sa.Column("request_id", sa.String(300), nullable=False, server_default="", comment="HTTP追踪ID"),
    sa.Column("details", sa.JSON, nullable=True, comment="变更元数据，不包含密钥或聊天正文"),
    *audit_columns(), comment="平台模型使用管理审计，只追加，不修改历史事件",
)
sa.Index("idx_ex_model_access_audit_time", access_audit.c.tenant_id, access_audit.c.create_date)

revision = "20261221_0005"
down_revision = "20261220_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    metadata.create_all(bind=op.get_bind(), checkfirst=False)


def downgrade() -> None:
    raise RuntimeError("审批、授权和审计不自动删除，请备份后制定恢复方案")
