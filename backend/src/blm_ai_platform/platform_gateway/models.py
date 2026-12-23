"""平台拥有的厂商配置与调试资源；不代表员工逻辑模型发布及授权"""

import sqlalchemy as sa
from sqlalchemy.dialects.mysql import DATETIME


metadata = sa.MetaData()


def audit_columns() -> list[sa.Column]:
    """公司共享配置按租户隔离，不按业务owner隔离"""
    return [
        sa.Column("tenant_id", sa.BigInteger, nullable=False, server_default="0", comment="租户ID"),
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
        sa.Column("lock_version", sa.BigInteger, nullable=False, server_default="0", comment="版本号"),
        sa.Column("modify_time_stamp", DATETIME(fsp=6), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)"), comment="更新时间UTC"),
    ]


model_provider = sa.Table(
    "fd_model_provider", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="厂商ID"),
    sa.Column("code", sa.String(300), nullable=False, server_default="", comment="厂商编码"),
    sa.Column("name", sa.String(300), nullable=False, server_default="", comment="厂商名称"),
    sa.Column("base_url", sa.String(300), nullable=False, server_default="", comment="服务地址"),
    sa.Column("status", sa.Integer, nullable=False, server_default="0", comment="状态：0=停用/1=启用"),
    sa.Column("timeout_seconds", sa.Integer, nullable=False, server_default="60", comment="请求超时（秒）"),
    sa.Column("credential_status", sa.Integer, nullable=False, server_default="0", comment="检查状态：0=待验证/1=成功/2=鉴权失败/3=请求异常"),
    sa.Column("checked_at", sa.DateTime, nullable=False, server_default=sa.text("'1970-01-01 00:00:00'"), comment="最近检查时间UTC"),
    *audit_columns(),
    comment="模型厂商表",
)
sa.Index("uq_fd_model_provider_code", model_provider.c.tenant_id, model_provider.c.code,
         unique=True, mysql_length={"code": 32})

model_credential = sa.Table(
    "fd_model_credential", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="厂商凭据ID"),
    sa.Column("provider_id", sa.BigInteger, nullable=False, server_default="0", comment="厂商ID"),
    sa.Column("ciphertext", sa.Text, nullable=True, comment="凭据密文"),
    sa.Column("encryption_version", sa.Integer, nullable=False, server_default="1", comment="加密版本"),
    sa.Column("status", sa.Integer, nullable=False, server_default="1", comment="状态：0=停用/1=启用"),
    *audit_columns(),
    sa.UniqueConstraint("tenant_id", "provider_id", name="uq_fd_model_credential_provider"),
    sa.Index("fk_fd_model_credential_provider", "provider_id"),
    comment="模型厂商凭据表",
)

model_resource = sa.Table(
    "fd_model_resource", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="厂商模型资源ID"),
    sa.Column("provider_id", sa.BigInteger, nullable=False, server_default="0", comment="厂商ID"),
    sa.Column("model_code", sa.String(300), nullable=False, server_default="", comment="模型编码"),
    sa.Column("name", sa.String(300), nullable=False, server_default="", comment="模型显示名称"),
    sa.Column("status", sa.Integer, nullable=False, server_default="0", comment="状态：0=停用/1=启用"),
    sa.Column("debug_max_tokens", sa.Integer, nullable=False, server_default="2048", comment="调试输出Token上限"),
    sa.Column("context_window", sa.Integer, nullable=False, server_default="0", comment="上下文Token上限"),
    sa.Column("thinking_mode", sa.Integer, nullable=False, server_default="2", comment="思考模式：2=关闭"),
    sa.Column("catalog_source", sa.Integer, nullable=False, server_default="0", comment="型号来源：0=未设置/1=官方目录/2=官方文档参考"),
    *audit_columns(),
    sa.Index("fk_fd_model_resource_provider", "provider_id"),
    comment="模型资源表",
)
sa.Index("uq_fd_model_resource_code", model_resource.c.tenant_id, model_resource.c.provider_id,
         model_resource.c.model_code, unique=True, mysql_length={"model_code": 128})

model_config_audit = sa.Table(
    "sys_model_config_audit", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="模型配置审计ID"),
    sa.Column("provider_id", sa.BigInteger, nullable=False, server_default="0", comment="厂商ID"),
    sa.Column("resource_id", sa.BigInteger, nullable=False, server_default="0", comment="资源ID"),
    sa.Column("action", sa.String(300), nullable=False, server_default="", comment="操作编码"),
    sa.Column("request_id", sa.String(300), nullable=False, server_default="", comment="请求追踪ID"),
    sa.Column("details", sa.JSON, nullable=True, comment="变更详情"),
    *audit_columns(),
    comment="模型配置审计表",
)
sa.Index("idx_ex_model_config_audit_provider", model_config_audit.c.tenant_id,
         model_config_audit.c.provider_id, model_config_audit.c.create_date)
