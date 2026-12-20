"""冻结模型厂商、凭据、资源与配置审计表结构，不包含真实密钥"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import DATETIME


metadata = sa.MetaData()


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


model_provider = sa.Table(
    "fd_model_provider", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="厂商ID"),
    sa.Column("code", sa.String(300), nullable=False, server_default="", comment="受支持厂商标识：deepseek/qwen"),
    sa.Column("name", sa.String(300), nullable=False, server_default="", comment="厂商显示名称"),
    sa.Column("base_url", sa.String(300), nullable=False, server_default="", comment="官方白名单HTTPS基础地址"),
    sa.Column("status", sa.Integer, nullable=False, server_default="0", comment="状态：0=停用/1=启用"),
    sa.Column("timeout_seconds", sa.Integer, nullable=False, server_default="60", comment="生成超时秒数，范围5至120"),
    sa.Column("credential_status", sa.Integer, nullable=False, server_default="0", comment="最近检查：0=待验证/1=成功/2=鉴权失败/3=请求异常"),
    sa.Column("checked_at", sa.DateTime, nullable=False, server_default=sa.text("'1970-01-01 00:00:00'"), comment="最近检查时间UTC"),
    *audit_columns(),
    comment="平台服务拥有的公司共享模型厂商配置",
)
sa.Index("uq_fd_model_provider_code", model_provider.c.tenant_id, model_provider.c.code,
         unique=True, mysql_length={"code": 32})

model_credential = sa.Table(
    "fd_model_credential", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="厂商凭据ID"),
    sa.Column("provider_id", sa.BigInteger, nullable=False, server_default="0", comment="厂商ID，每厂商一份当前凭据"),
    sa.Column("ciphertext", sa.Text, nullable=True, comment="Fernet认证加密密文，不返回客户端；主密钥在数据库之外"),
    sa.Column("encryption_version", sa.Integer, nullable=False, server_default="1", comment="当前加密格式版本1"),
    sa.Column("status", sa.Integer, nullable=False, server_default="1", comment="状态：0=停用/1=启用"),
    *audit_columns(),
    sa.UniqueConstraint("tenant_id", "provider_id", name="uq_fd_model_credential_provider"),
    sa.ForeignKeyConstraint(["provider_id"], ["fd_model_provider.id"], name="fk_fd_model_credential_provider"),
    comment="平台服务拥有的公司共享厂商凭据，只有服务端解密",
)

model_resource = sa.Table(
    "fd_model_resource", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="厂商模型资源ID"),
    sa.Column("provider_id", sa.BigInteger, nullable=False, server_default="0", comment="厂商ID"),
    sa.Column("model_code", sa.String(300), nullable=False, server_default="", comment="厂商模型代号，最多128字符"),
    sa.Column("name", sa.String(300), nullable=False, server_default="", comment="模型显示名称"),
    sa.Column("status", sa.Integer, nullable=False, server_default="0", comment="调试状态：0=停用/1=启用，不代表员工已授权"),
    sa.Column("debug_max_tokens", sa.Integer, nullable=False, server_default="2048", comment="管理员单轮输出限制，32至2048"),
    sa.Column("context_window", sa.Integer, nullable=False, server_default="0", comment="厂商上下文窗口，0=未登记"),
    sa.Column("thinking_mode", sa.Integer, nullable=False, server_default="2", comment="当前适配模式：2=关闭思考；不支持任意思考配置"),
    sa.Column("catalog_source", sa.Integer, nullable=False, server_default="0", comment="型号来源：0=未设置/1=官方目录/2=官方文档参考"),
    *audit_columns(),
    sa.ForeignKeyConstraint(["provider_id"], ["fd_model_provider.id"], name="fk_fd_model_resource_provider"),
    comment="平台共享厂商模型资源，不等同已发布逻辑模型或员工使用授权",
)
sa.Index("uq_fd_model_resource_code", model_resource.c.tenant_id, model_resource.c.provider_id,
         model_resource.c.model_code, unique=True, mysql_length={"model_code": 128})

model_config_audit = sa.Table(
    "ex_model_config_audit", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="模型配置审计ID"),
    sa.Column("provider_id", sa.BigInteger, nullable=False, server_default="0", comment="厂商ID"),
    sa.Column("resource_id", sa.BigInteger, nullable=False, server_default="0", comment="资源ID，0=厂商级操作"),
    sa.Column("action", sa.String(300), nullable=False, server_default="", comment="配置操作码，不包含凭据"),
    sa.Column("request_id", sa.String(300), nullable=False, server_default="", comment="请求追踪ID"),
    sa.Column("details", sa.JSON, nullable=True, comment="配置变更元数据，不记录明文密钥、密文或生成正文"),
    *audit_columns(),
    comment="平台公司共享模型配置审计，运行账号仅追加和查询",
)
sa.Index("idx_ex_model_config_audit_provider", model_config_audit.c.tenant_id,
         model_config_audit.c.provider_id, model_config_audit.c.create_date)

revision = "20261220_0004"
down_revision = "20261220_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    metadata.create_all(bind=op.get_bind(), checkfirst=False)


def downgrade() -> None:
    raise RuntimeError("模型配置迁移不自动回退，请备份后制定保留凭据和审计的恢复方案")