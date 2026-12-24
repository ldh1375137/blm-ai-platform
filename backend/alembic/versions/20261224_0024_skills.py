"""冻结Skill配置、版本、授权、审计和Chat版本关联，不调用外部服务"""

import sqlalchemy as sa
from sqlalchemy.dialects.mysql import DATETIME
from alembic import op

revision = "20261224_0024"
down_revision = "20261224_0023"
branch_labels = None
depends_on = None


def column(name, kind, comment, default="0"):
    return sa.Column(name, kind, nullable=False, server_default=default, comment=comment)


def identity():
    return sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False, server_default="0", comment="记录ID")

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


metadata = sa.MetaData()

skill = sa.Table(
    "fd_skill", metadata, identity(),
    column("code", sa.String(300), "技能编码", ""),
    column("name", sa.String(300), "技能名称", ""),
    column("description", sa.String(1000), "用途说明", ""),
    sa.Column("instructions", sa.Text, nullable=True, comment="任务说明"),
    sa.Column("tools", sa.JSON, nullable=True, comment="允许使用的工具名称"),
    column("example", sa.String(1000), "使用示例", ""),
    column("status", sa.Integer, "状态：0=草稿/1=已发布/2=已停用"),
    column("published_version_id", sa.BigInteger, "当前发布版本ID"),
    column("version_number", sa.Integer, "已发布版本号"),
    *audit_columns(), comment="技能表",
)
sa.Index("uq_skill_code", skill.c.tenant_id, skill.c.code, unique=True, mysql_length={"code": 64})

skill_version = sa.Table(
    "fd_skill_version", metadata, identity(),
    column("skill_id", sa.BigInteger, "技能ID"),
    column("version", sa.Integer, "发布版本号"),
    sa.Column("snapshot", sa.JSON, nullable=True, comment="技能内容快照"),
    *audit_columns(), comment="技能版本表",
)
sa.UniqueConstraint(skill_version.c.tenant_id, skill_version.c.skill_id, skill_version.c.version,
    name="uq_skill_version")

skill_role = sa.Table(
    "fd_skill_role", metadata, identity(),
    column("skill_id", sa.BigInteger, "技能ID"),
    column("role_id", sa.BigInteger, "授权角色ID"),
    *audit_columns(), comment="技能角色授权表",
)
sa.UniqueConstraint(skill_role.c.tenant_id, skill_role.c.skill_id, skill_role.c.role_id, name="uq_skill_role")

skill_audit = sa.Table(
    "sys_skill_audit", metadata, identity(),
    column("skill_id", sa.BigInteger, "技能ID"),
    column("action", sa.String(300), "操作名称", ""),
    column("request_id", sa.String(300), "请求ID", ""),
    sa.Column("details", sa.JSON, nullable=True, comment="操作明细"),
    *audit_columns(), comment="技能管理审计表",
)
sa.Index("ix_skill_audit_skill", skill_audit.c.tenant_id, skill_audit.c.skill_id, skill_audit.c.id)


def upgrade():
    connection = op.get_bind()
    occupied = connection.execute(sa.text(
        "SELECT id FROM sys_menu WHERE id IN (106,209) OR path IN ('/skills','/skills/manage')")).first()
    if occupied:
        raise RuntimeError("Skill菜单ID或路径已占用，停止迁移，请核对菜单配置")
    metadata.create_all(connection)
    op.add_column("od_chat_run", column("skill_id", sa.BigInteger, "技能ID"))
    op.add_column("od_chat_run", column("skill_version_id", sa.BigInteger, "技能版本ID"))
    op.add_column("od_chat_run", sa.Column("skill_snapshot", sa.JSON, nullable=True, comment="本次技能内容快照"))
    connection.execute(skill.insert().values(id=1, code="outbound-progress", name="出库进度查询",
        description="按完整出库单号查询当前身份可见的出库进度，解释状态及查询异常",
        instructions="## 执行步骤\n1. 没有完整出库单号时先询问，不猜测单号\n"
            "2. 调用出库进度工具，使用本轮返回的事实回答\n"
            "3. 按业务返回的状态名称解释进度，没有名称时说明含义待确认，不推测完成时间\n"
            "4. 空结果说明未查询到或当前身份不可见，不能直接断言订单不存在\n"
            "5. 工具失败时如实说明，不编造结果，不绕过权限，也不重复同一失败查询\n"
            "## 回答要求\n列明单号、业务状态和接口返回的关键进度；没有返回的信息明确说明",
        tools=["outbound_progress"], example="请查询出库单【完整单号】的当前进度",
        create_user_name="skill-migration", modify_user_name="skill-migration"))
    connection.execute(sa.text("""INSERT INTO sys_menu
        (id,parent_id,name,path,icon,kind,sort_order,visible,status,create_user_name,modify_user_name)
        VALUES (106,10,'技能中心','/skills','book',2,25,1,1,'skill-migration','skill-migration'),
        (209,20,'Skill管理','/skills/manage','book',2,40,1,1,'skill-migration','skill-migration')"""))
    connection.execute(sa.text("""INSERT INTO sys_role_menu
        (id,role_id,menu_id,create_user_name,modify_user_name)
        SELECT UUID_SHORT(), sr.id,106,'skill-migration','skill-migration' FROM sys_role sr
        WHERE sr.tenant_id=0 AND sr.is_deleted=0 AND sr.status=1"""))
    connection.execute(sa.text("""INSERT INTO sys_role_menu
        (id,role_id,menu_id,create_user_name,modify_user_name)
        VALUES (UUID_SHORT(),4,209,'skill-migration','skill-migration')"""))
    connection.execute(skill_audit.insert().values(id=1, skill_id=1, action="skill:create",
        details=dict(source="migration", status="draft"),
        create_user_name="skill-migration", modify_user_name="skill-migration"))


def downgrade():
    raise RuntimeError("Skill包含发布版本、授权和运行历史，不支持自动删除回退")
