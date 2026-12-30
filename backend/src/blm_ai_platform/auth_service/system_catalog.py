"""系统配置允许绑定的已实现路由和操作，不将数据库内容作为可执行代码"""

import json
from pathlib import Path

import sqlalchemy as sa

from blm_ai_platform.shared.db.schema import BUSINESS_TOOL_CONFIG_REVISION

PERMISSIONS = {
    "user:read": "查看用户", "department:read": "查看部门", "audit:read": "查看审计",
    "role:assign": "分配角色",
    "model:manage": "管理模型", "system:role:manage": "管理角色", "system:menu:manage": "管理菜单",
    "system:dict:manage": "管理字典",
}
ADMIN_ONLY = {"role:assign", "model:manage", "system:role:manage", "system:menu:manage"}
ROUTES = {
    "/chat": "",
    "/": "", "/model-catalog": "", "/usage": "", "/team-usage": "", "/api-keys": "", "/security": "", "/tools": "",
    "/models": "model:manage", "/approvals": "model:manage", "/model-publishing": "model:manage", "/employee-keys": "model:manage",
    "/invocation-settings": "model:manage", "/accounts": "user:read", "/organization": "department:read",
    "/roles": "system:role:manage", "/menus": "system:menu:manage", "/dictionaries": "system:dict:manage",
    "/identity-audits": "audit:read", "/services": "model:manage",
    "/budget-settings": "model:manage",
    "/mcp/tools": "", "/mcp/servers": "", "/mcp/audits": "", "/mcp/calls": "",
    "/skills": "", "/skills/manage": "model:manage",
    "/agents": "agent:read",
    "/agents/tasks": "agent:read", "/agents/releases": "agent:read",
    "/skills/releases": "skill:read", "/skills/audits": "skill:read",
}
ICONS = ["dashboard", "boxes", "users", "building", "shield", "menu", "book", "audit", "activity", "settings", "key", "clipboard", "chart", "plug"]
DEFAULT_MENUS = [
    (20, 0, "资源管理", "", "boxes", 1, 20),
    (50, 0, "用量与成本", "", "chart", 1, 25),
    (30, 0, "系统管理", "", "settings", 1, 30),
    (40, 0, "个人中心", "", "users", 1, 40),
    (101, 0, "欢迎页", "/", "dashboard", 2, 1),
    (105, 0, "Chat 对话", "/chat", "book", 2, 2),
    (102, 20, "内部模型", "/model-catalog", "boxes", 2, 26),
    (104, 50, "我的用量", "/usage", "activity", 2, 5),
    (201, 20, "模型接入", "/models", "boxes", 2, 10),
    (202, 20, "模型发布", "/model-publishing", "boxes", 2, 20),
    (203, 20, "使用审批", "/approvals", "clipboard", 2, 30),
    (204, 50, "成本趋势", "/invocation-settings", "chart", 2, 20),
    (205, 60, "工具目录", "/mcp/tools", "settings", 2, 10),
    (206, 50, "员工用量", "/team-usage", "activity", 2, 10),
    (207, 20, "员工密钥", "/employee-keys", "key", 2, 70),
    (301, 30, "用户管理", "/accounts", "users", 2, 10),
    (302, 30, "部门管理", "/organization", "building", 2, 20),
    (303, 70, "角色管理", "/roles", "shield", 2, 10),
    (304, 70, "菜单管理", "/menus", "menu", 2, 20),
    (305, 30, "字典管理", "/dictionaries", "book", 2, 50),
    (306, 30, "操作审计", "/identity-audits", "audit", 2, 60),
    (307, 30, "服务监控", "/services", "activity", 2, 70),
    (401, 40, "访问密钥", "/api-keys", "key", 2, 10),
    (402, 40, "个人资料", "/security", "shield", 2, 20),
    (208, 20, "预算配置", "/budget-settings", "settings", 2, 25),
    (60, 0, "MCP 管理", "", "plug", 1, 23),
    (601, 60, "MCP 服务", "/mcp/servers", "boxes", 2, 20),
    (602, 60, "管理审计", "/mcp/audits", "audit", 2, 30),
    (603, 60, "调用记录", "/mcp/calls", "clipboard", 2, 40),
    (90, 0, "Skill管理", "", "book", 1, 24),
    (100, 0, "Agent管理", "", "boxes", 1, 24),
    (106, 90, "Skill配置", "/skills", "book", 2, 10),
    (901, 90, "版本与发布", "/skills/releases", "clipboard", 2, 20),
    (902, 90, "操作日志", "/skills/audits", "audit", 2, 30),
    (107, 100, "Agent配置", "/agents", "boxes", 2, 10),
    (1001, 100, "任务管理", "/agents/tasks", "activity", 2, 20),
    (1002, 100, "评测与发布", "/agents/releases", "clipboard", 2, 30),
    (70, 0, "权限管理", "", "shield", 1, 31),
    (80, 0, "集成管理", "", "plug", 1, 32),
    (310, 70, "权限中心", "/permissions", "shield", 2, 30),
    (311, 80, "业务连接", "/connections", "plug", 2, 10),
    (312, 80, "应用接入", "/client-applications", "boxes", 2, 20),
]

# 固定动作目录；通配仅覆盖能力，不覆盖资源、凭据和业务范围
PERMISSIONS.update({
    "business:identity:manage":"管理业务账号绑定",
    "*": "全局能力（高权限）", "access:manage": "管理资源访问", "permission:grant": "授予个人权限",
    "admin:delegation:manage": "管理委派", "admin:approval:decide": "审批授权",
    "model:read": "查看模型配置", "model:edit": "编辑模型配置", "model:publish": "发布模型",
    "model:subscription:review": "审批模型订阅", "budget:manage": "管理预算", "cost:read": "查看费用",
    "skill:read": "查看Skill", "skill:edit": "编辑Skill", "skill:publish": "发布Skill", "skill:delete": "删除Skill",
    "mcp:read": "查看MCP配置", "mcp:edit": "编辑MCP配置", "mcp:publish": "发布MCP工具",
    "connector:read": "查看连接", "connector:edit": "维护连接", "credential:use": "使用凭据",
    "credential:create": "新增凭据", "credential:update": "更新凭据", "credential:delete": "删除凭据",
    "app:create": "创建应用", "app:read": "查看应用", "app:edit": "维护应用", "key:manage": "管理密钥",
    "log:metadata:read": "查看运行元数据", "log:content:read": "查看运行正文", "log:export": "导出日志",
    "trace:config": "维护追踪配置",
})
for domain, actions in {"agent": ["create","read","edit","run","publish","approve"],
    "flow": ["create","read","edit","run","publish","resume","cancel"],
    "kb": ["create","read","edit","upload","download"]}.items():
    PERMISSIONS.update({domain+":"+action: domain+" / "+action for action in actions})
ROUTES.update({"/permissions": "", "/connections": "connector:read", "/client-applications": "app:read"})

ROUTES.update({"/skills":"skill:read", "/skills/manage":"skill:edit", "/models":"model:read",
    "/model-publishing":"model:publish", "/approvals":"model:subscription:review",
    "/employee-keys":"key:manage", "/budget-settings":"budget:manage", "/invocation-settings":"cost:read",
    "/mcp/servers":"mcp:read", "/mcp/audits":"log:metadata:read"})
PERMISSIONS["tool:*"] = "tool全部能力（不包含对象授权）"


async def tool_permissions(db):
    remote_names = (await db.scalars(sa.text(
        "SELECT DISTINCT name FROM fd_mcp_tool_version WHERE tenant_id=0 AND is_deleted=0"))).all()
    permissions = {f"tool:{name}:call": f"调用工具：{name}" for name in remote_names}
    if await db.scalar(sa.text("SELECT version_num FROM alembic_version")) == BUSINESS_TOOL_CONFIG_REVISION:
        rows = (await db.execute(sa.text("SELECT name, JSON_UNQUOTE(JSON_EXTRACT(definition, '$.title')) AS title "
            "FROM fd_mcp_builtin_tool_config"))).all()
        permissions.update({f"tool:{name}:call": f"调用工具：{title or name}" for name, title in rows})
    else:
        path = Path(__file__).resolve().parents[3] / "config/business-tools.test.json"
        for tool in json.loads(path.read_text(encoding="utf-8")):
            permissions[f"tool:{tool['name']}:call"] = f"调用工具：{tool.get('title') or tool['name']}"
    return permissions


for domain in {k.split(":",1)[0] for k in list(PERMISSIONS) if ":" in k}:
    PERMISSIONS[domain+":*"] = domain+"全部能力（不包含对象授权）"

# 欢迎页快捷入口，仍按数据库菜单及当前能力过滤
WELCOME_ENTRY_MENUS = {30, 60, 80, 90, 100, 102, 105}
