"""M1 Agent定义、不可变候选版本、审计及禁用的菜单入口。"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import DATETIME

revision = "20261228_0029"
down_revision = "20261225_0028"
branch_labels = None
depends_on = None


def column(name, kind, comment, default="0"):
    return sa.Column(name, kind, nullable=False, server_default=default, comment=comment)


def identity():
    return sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="记录ID")


def audit_columns():
    return [
        column("tenant_id", sa.BigInteger, "租户ID"),
        column("create_user_id", sa.BigInteger, "创建人ID"),
        column("create_date", sa.DateTime, "创建时间UTC", sa.text("CURRENT_TIMESTAMP")),
        column("create_user_name", sa.String(64), "创建人", ""),
        column("modify_user_id", sa.BigInteger, "修改人ID"),
        column("modify_date", sa.DateTime, "修改时间UTC", sa.text("CURRENT_TIMESTAMP")),
        column("modify_user_name", sa.String(64), "修改人", ""),
        column("delete_user_id", sa.BigInteger, "删除人ID"),
        column("delete_date", sa.DateTime, "删除时间UTC", sa.text("'1970-01-01 00:00:00'")),
        column("delete_user_name", sa.String(64), "删除人", ""),
        column("is_deleted", sa.Integer, "是否删除：0=否/1=是"),
        column("lock_version", sa.BigInteger, "版本号"),
        column("modify_time_stamp", DATETIME(fsp=6), "更新时间UTC",
            sa.text("CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)")),
    ]


def upgrade():
    connection = op.get_bind()
    occupied = connection.execute(sa.text("SELECT id FROM sys_menu WHERE id=107 OR path='/agents'")).first()
    if occupied:
        raise RuntimeError("Agent菜单ID或路径已占用，停止迁移，请先核对")
    op.create_table("fd_agent", identity(),
        column("code", sa.String(300), "Agent编码", ""),
        column("name", sa.String(300), "Agent名称", ""),
        sa.Column("description", sa.Text, nullable=True, comment="用途说明"),
        sa.Column("draft", sa.JSON, nullable=True, comment="草稿配置"),
        column("published_version_id", sa.BigInteger, "当前发布版本ID"),
        column("status", sa.Integer, "状态：0=草稿/1=已发布/2=已停用"),
        *audit_columns(), comment="Agent定义表")
    op.create_index("uq_agent_code", "fd_agent", ["tenant_id", "code"], unique=True, mysql_length={"code": 100})
    op.create_index("ix_agent_status", "fd_agent", ["tenant_id", "status", "id"])
    op.create_table("fd_agent_version", identity(),
        column("agent_id", sa.BigInteger, "AgentID"),
        column("version_no", sa.BigInteger, "候选版本号"),
        sa.Column("artifact", sa.JSON, nullable=True, comment="版本产物"),
        column("artifact_hash", sa.String(300), "产物摘要", ""),
        column("schema_version", sa.Integer, "产物结构版本"),
        column("gate_policy_version", sa.BigInteger, "发布门禁策略版本"),
        *audit_columns(), sa.UniqueConstraint("tenant_id", "agent_id", "version_no", name="uq_agent_version"),
        comment="Agent版本表")
    op.create_table("sys_agent_audit", identity(),
        column("agent_id", sa.BigInteger, "AgentID"),
        column("version_id", sa.BigInteger, "版本ID"),
        column("run_id", sa.BigInteger, "运行ID"),
        column("actor_user_id", sa.BigInteger, "操作人ID"),
        column("action", sa.String(300), "操作名称", ""),
        column("request_id", sa.String(300), "请求ID", ""),
        sa.Column("before_summary", sa.JSON, nullable=True, comment="变更前摘要"),
        sa.Column("after_summary", sa.JSON, nullable=True, comment="变更后摘要"),
        column("result", sa.Integer, "结果：0=未完成/1=成功"),
        *audit_columns(), comment="Agent操作日志表")
    op.create_index("ix_agent_audit", "sys_agent_audit", ["tenant_id", "agent_id", "create_date", "id"])
    # 菜单先关闭，不分配角色菜单；服务开关、授权和验收就绪后再启用。
    connection.execute(sa.text("INSERT INTO sys_menu "
        "(id,parent_id,name,path,icon,kind,sort_order,status,visible) "
        "VALUES (107,10,'Agent管理','/agents','boxes',2,30,0,1)"))


def downgrade():
    raise RuntimeError("候选版本和审计须保留，请协调兼容代码和备份恢复，不自动删表")
