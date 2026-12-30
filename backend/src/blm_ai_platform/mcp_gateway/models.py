"""MCP服务独占的登记、版本、执行和审计数据，不保存工具输入输出正文"""

import sqlalchemy as sa

from blm_ai_platform.platform_gateway.models import audit_columns

metadata = sa.MetaData()

builtin_catalog = sa.Table("fd_mcp_builtin_catalog", metadata,
    sa.Column("business_system", sa.String(3), primary_key=True),
    sa.Column("name", sa.String(100), nullable=False, server_default=""),
    sa.Column("owner", sa.String(100), nullable=False, server_default=""),
    sa.Column("removed_tools", sa.JSON, nullable=False),
    sa.Column("is_deleted", sa.Integer, nullable=False),
    sa.Column("lock_version", sa.BigInteger, nullable=False))


builtin_tool_config = sa.Table("fd_mcp_builtin_tool_config", metadata,
    sa.Column("name", sa.String(64), primary_key=True),
    sa.Column("business_system", sa.String(3), nullable=False),
    sa.Column("definition", sa.JSON, nullable=False),
    sa.Column("enabled", sa.Integer, nullable=False),
    sa.Column("sort_order", sa.Integer, nullable=False))


def column(name, kind, comment, default="0"):
    return sa.Column(name, kind, nullable=False, server_default=default, comment=comment)


def identity():
    return sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="记录ID")


server = sa.Table("fd_mcp_server", metadata, identity(),
    column("name", sa.String(300), "服务名称", ""),
    column("endpoint", sa.String(1000), "服务地址", ""),
    column("owner", sa.String(300), "业务负责人", ""),
    column("environment", sa.Integer, "环境：1=测试/2=生产"),
    column("credential_ref", sa.String(300), "凭据引用", ""),
    column("status", sa.Integer, "状态：0=停用/1=启用"),
    *audit_columns(), comment="MCP服务表")

tool = sa.Table("fd_mcp_tool_version", metadata, identity(),
    column("server_id", sa.BigInteger, "所属服务ID"),
    column("name", sa.String(300), "工具名称", ""),
    column("snapshot_digest", sa.String(300), "契约快照摘要", ""),
    sa.Column("snapshot", sa.JSON, nullable=True, comment="工具契约快照"),
    column("status", sa.Integer, "状态：0=待审核/1=已发布/2=已停用"),
    sa.Column("acl", sa.JSON, nullable=True, comment="访问授权列表"),
    column("review_note", sa.String(1000), "审核说明", ""),
    *audit_columns(), comment="MCP工具版本表")
sa.UniqueConstraint(tool.c.tenant_id, tool.c.server_id, tool.c.snapshot_digest, name="uq_mcp_tool_snapshot")

call = sa.Table("od_mcp_call", metadata, identity(),
    column("user_id", sa.BigInteger, "调用员工ID"),
    column("department_id", sa.BigInteger, "部门ID快照"),
    column("tool_id", sa.BigInteger, "工具版本ID"),
    column("server_id", sa.BigInteger, "服务ID"),
    column("request_key", sa.String(300), "调用幂等UUID", ""),
    column("arguments_digest", sa.String(300), "参数摘要", ""),
    column("request_id", sa.String(300), "请求追踪ID", ""),
    column("status", sa.Integer, "状态：1=执行中/2=成功/3=空结果/4=拒绝/5=超时/6=上游失败/7=契约异常/8=中断未知"),
    column("error_code", sa.String(300), "错误码", ""),
    column("elapsed_ms", sa.BigInteger, "耗时（毫秒）"),
    column("result_bytes", sa.BigInteger, "结果字节数"),
    *audit_columns(), comment="MCP调用记录表")
sa.UniqueConstraint(call.c.tenant_id, call.c.user_id, call.c.request_key, name="uq_mcp_call_command")
sa.Index("ix_mcp_call_active", call.c.server_id, call.c.status, call.c.create_date)

audit = sa.Table("sys_mcp_audit", metadata, identity(),
    column("action", sa.String(300), "操作编码", ""),
    column("target_id", sa.BigInteger, "对象ID"),
    column("request_id", sa.String(300), "请求追踪ID", ""),
    sa.Column("details", sa.JSON, nullable=True, comment="变更详情"),
    *audit_columns(), comment="MCP审计表")


business_scope = sa.Table("sys_user_business_binding", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="中台用户ID"),
    column("source_digest", sa.String(300), "数据源摘要", ""),
    sa.Column("oms_identities", sa.JSON, nullable=True, comment="OMS货主身份列表"),
    sa.Column("owners", sa.JSON, nullable=True, comment="货主授权列表"),
    sa.Column("warehouses", sa.JSON, nullable=True, comment="仓库授权列表"),
    column("business_user_id", sa.BigInteger, "业务用户ID"),
    column("business_tenant_id", sa.BigInteger, "业务租户ID"),
    column("business_system", sa.String(300), "业务系统", ""),
    *audit_columns(), comment="用户业务账号绑定表")


business_credential = sa.Table("sys_user_business_credential", metadata,
    sa.Column("user_id", sa.BigInteger, primary_key=True, autoincrement=False, comment="中台用户ID"),
    sa.Column("business_user_id", sa.BigInteger, nullable=False, comment="业务用户ID"),
    sa.Column("binding_version", sa.BigInteger, nullable=False, comment="绑定版本"),
    sa.Column("source_digest", sa.String(64), nullable=False, comment="业务数据源摘要"),
    sa.Column("credential_ciphertext", sa.Text, nullable=True, comment="加密登录凭据"),
    sa.Column("auto_renew", sa.Boolean, nullable=False, comment="自动续期"),
    sa.Column("status", sa.String(16), nullable=False, comment="状态 active正常 retry重试 paused暂停"),
    sa.Column("last_renew_time", sa.DateTime, nullable=True, comment="最近自动续期时间UTC"),
    sa.Column("next_renew_time", sa.DateTime, nullable=False, comment="下次续期时间UTC"),
    sa.Column("last_used_time", sa.DateTime, nullable=False, comment="最近使用时间UTC"),
    sa.Column("expires_at", sa.DateTime, nullable=False, comment="授权到期时间UTC"),
    sa.Column("failure_count", sa.Integer, nullable=False, server_default="0", comment="失败次数"),
    sa.Column("failure_reason", sa.String(80), nullable=False, server_default="", comment="失败原因"),
    sa.Column("lock_version", sa.BigInteger, nullable=False, server_default="1", comment="版本号"),
    sa.Index("ix_business_renew_due", "auto_renew", "next_renew_time"),
    comment="员工业务授权凭据表")
