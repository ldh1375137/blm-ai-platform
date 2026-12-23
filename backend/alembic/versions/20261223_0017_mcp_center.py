"""冻结MCP服务、工具版本、调用与审计结构，不访问远程服务"""

import sqlalchemy as sa

from alembic import op
from sqlalchemy.dialects.mysql import DATETIME

revision = "20261223_0017"
down_revision = "20261223_0016"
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


metadata = sa.MetaData()


def column(name, kind, comment, default="0"):
    return sa.Column(name, kind, nullable=False, server_default=default, comment=comment)


def identity():
    return sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="记录ID")


server = sa.Table("fd_mcp_server", metadata, identity(),
    column("name", sa.String(300), "服务名称", ""),
    column("endpoint", sa.String(1000), "管理员固定的Streamable HTTP地址", ""),
    column("owner", sa.String(300), "业务负责人", ""),
    column("environment", sa.Integer, "环境：1=测试/2=生产"),
    column("credential_ref", sa.String(300), "MCP服务配置中的凭据引用，空为无认证", ""),
    column("status", sa.Integer, "状态：0=停用/1=启用"),
    *audit_columns(), comment="远程MCP服务；仅公司公共只读资源")

tool = sa.Table("fd_mcp_tool_version", metadata, identity(),
    column("server_id", sa.BigInteger, "所属服务ID"),
    column("name", sa.String(300), "远程工具名，区分大小写", ""),
    column("snapshot_digest", sa.String(300), "服务与工具契约快照摘要", ""),
    sa.Column("snapshot", sa.JSON, nullable=True, comment="发现时的工具元数据与输入输出Schema"),
    column("status", sa.Integer, "状态：0=待审核/1=已发布/2=已停用"),
    sa.Column("acl", sa.JSON, nullable=True, comment="发布时固定的用户、角色和直属部门ID列表"),
    column("review_note", sa.String(1000), "管理员只读及公共资源核查依据", ""),
    *audit_columns(), comment="不可变工具契约快照；发现变化生成新版本，不自动替换授权")
sa.UniqueConstraint(tool.c.tenant_id, tool.c.server_id, tool.c.snapshot_digest, name="uq_mcp_tool_snapshot")

call = sa.Table("od_mcp_call", metadata, identity(),
    column("user_id", sa.BigInteger, "调用员工ID"),
    column("department_id", sa.BigInteger, "调用时直属部门ID"),
    column("tool_id", sa.BigInteger, "工具版本ID"),
    column("server_id", sa.BigInteger, "服务ID"),
    column("request_key", sa.String(300), "调用幂等UUID", ""),
    column("arguments_digest", sa.String(300), "规范化参数摘要，不保存正文", ""),
    column("request_id", sa.String(300), "平台请求追踪ID", ""),
    column("status", sa.Integer, "状态：1=执行中/2=成功/3=空结果/4=拒绝/5=超时/6=上游失败/7=契约异常/8=中断未知"),
    column("error_code", sa.String(300), "受控错误码", ""),
    column("elapsed_ms", sa.BigInteger, "耗时毫秒"),
    column("result_bytes", sa.BigInteger, "结果字节数，仅统计不保存正文"),
    *audit_columns(), comment="工具调用状态与元数据；相同幂等键不重发，不缓存结果正文")
sa.UniqueConstraint(call.c.tenant_id, call.c.user_id, call.c.request_key, name="uq_mcp_call_command")
sa.Index("ix_mcp_call_active", call.c.server_id, call.c.status, call.c.create_date)

audit = sa.Table("od_mcp_audit", metadata, identity(),
    column("action", sa.String(300), "登记、发现、发布、停用及调用拒绝动作", ""),
    column("target_id", sa.BigInteger, "对象ID"),
    column("request_id", sa.String(300), "请求追踪ID", ""),
    sa.Column("details", sa.JSON, nullable=True, comment="状态、版本等元数据，不含凭据或工具正文"),
    *audit_columns(), comment="MCP管理及拒绝审计")



def upgrade() -> None:
    connection = op.get_bind()
    for table in metadata.sorted_tables:
        table.create(connection)
    connection.execute(sa.text("UPDATE fd_system_menu SET name='MCP 中心' WHERE id=205 AND path='/tools' AND tenant_id=0 AND is_deleted=0"))


def downgrade() -> None:
    raise RuntimeError("MCP版本、授权和调用记录需保持可追溯，不自动删除")
