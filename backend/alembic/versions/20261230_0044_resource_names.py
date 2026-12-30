"""统一内置操作资源中文名称"""
from alembic import op
import sqlalchemy as sa

revision = "20261230_0044"
down_revision = "20261230_0043"

NAMES = [
    ("skill:read", "查看Skill", "查看技能"),
    ("skill:edit", "编辑Skill", "编辑技能"),
    ("skill:publish", "发布Skill", "发布技能"),
    ("skill:delete", "删除Skill", "删除技能"),
    ("mcp:read", "查看MCP配置", "查看模型上下文协议配置"),
    ("mcp:edit", "编辑MCP配置", "编辑模型上下文协议配置"),
    ("mcp:publish", "发布MCP工具", "发布模型上下文协议工具"),
    ("agent:create", "agent / create", "创建智能体"),
    ("agent:read", "agent / read", "查看智能体"),
    ("agent:edit", "agent / edit", "编辑智能体"),
    ("agent:run", "agent / run", "运行智能体"),
    ("agent:publish", "agent / publish", "发布智能体"),
    ("agent:approve", "agent / approve", "审批智能体"),
    ("flow:create", "flow / create", "创建工作流"),
    ("flow:read", "flow / read", "查看工作流"),
    ("flow:edit", "flow / edit", "编辑工作流"),
    ("flow:run", "flow / run", "运行工作流"),
    ("flow:publish", "flow / publish", "发布工作流"),
    ("flow:resume", "flow / resume", "恢复工作流"),
    ("flow:cancel", "flow / cancel", "取消工作流"),
    ("kb:create", "kb / create", "创建知识库"),
    ("kb:read", "kb / read", "查看知识库"),
    ("kb:edit", "kb / edit", "编辑知识库"),
    ("kb:upload", "kb / upload", "上传知识库文件"),
    ("kb:download", "kb / download", "下载知识库文件"),
]


def upgrade():
    op.get_bind().execute(sa.text(
        "UPDATE sys_operation_resource SET name=:name, lock_version=lock_version+1 "
        "WHERE builtin=1 AND is_deleted=0 AND code=:code AND name=:old"),
        [dict(code=code, old=old, name=name) for code, old, name in NAMES])


def downgrade():
    raise RuntimeError("请通过前向迁移保留已配置的操作资源")
