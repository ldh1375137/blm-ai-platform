"""公司共享技能配置与不可变发布版本，使用资格由角色关系限定"""

import sqlalchemy as sa

from blm_ai_platform.platform_gateway.invocation_models import column, identity
from blm_ai_platform.platform_gateway.models import audit_columns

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
