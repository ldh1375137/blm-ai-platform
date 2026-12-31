"""系统配置允许绑定的已实现路由和操作，不将数据库内容作为可执行代码"""

ADMIN_ONLY = {"role:assign", "model:manage", "system:role:manage", "system:menu:manage"}
ROUTES = {
    "/chat": "",
    "/": "", "/model-catalog": "", "/usage": "", "/team-usage": "", "/api-keys": "", "/security": "", "/tools": "",
    "/models": "model:manage", "/employee-keys": "model:manage",
    "/invocation-settings": "model:manage", "/accounts": "user:read", "/organization": "department:read",
    "/roles": "system:role:manage", "/menus": "system:menu:manage", "/dictionaries": "system:dict:manage",
    "/identity-audits": "audit:read", "/services": "model:manage",
    "/budget-settings": "model:manage",
    "/mcp/tools": "", "/mcp/servers": "", "/mcp/audits": "", "/mcp/calls": "",
    "/skills": "", "/skills/manage": "model:manage",
    "/agents": "agent:read",
    "/agents/versions": "agent:read",
    "/agents/evaluations": "agent:read",
    "/agents/tasks": "agent:read",
    "/skills/audits": "skill:read",
}
ICONS = [
    "home", "chat", "dashboard", "model", "plug", "skill", "agent", "cost",
    "settings", "integration", "personal", "skillLibrary", "clipboard", "chip", "budget", "layers",
    "employeeKey", "users", "building", "shield", "tree", "resources", "book", "audit",
    "monitor", "key", "profile", "usage", "teamUsage", "chart", "server", "tools",
    "review", "calls", "link", "application", "skillConfig", "log", "agentConfig", "tasks",
    "release", "menu", "boxes", "activity",
]
DEFAULT_MENUS = [
    (20, 0, "资源管理", "", "model", 1, 20),
    (50, 0, "用量与成本", "", "cost", 1, 25),
    (30, 0, "系统管理", "", "settings", 1, 30),
    (40, 0, "个人中心", "", "personal", 1, 40),
    (101, 0, "欢迎页", "/", "home", 2, 1),
    (105, 0, "Chat 对话", "/chat", "chat", 2, 2),
    (102, 20, "逻辑模型", "/model-catalog", "layers", 2, 26),
    (104, 50, "我的用量", "/usage", "usage", 2, 5),
    (201, 20, "模型接入", "/models", "chip", 2, 10),
    (204, 50, "成本趋势", "/invocation-settings", "chart", 2, 20),
    (205, 60, "工具目录", "/mcp/tools", "tools", 2, 10),
    (206, 50, "员工用量", "/team-usage", "teamUsage", 2, 10),
    (207, 20, "员工密钥", "/employee-keys", "employeeKey", 2, 70),
    (301, 30, "用户管理", "/accounts", "users", 2, 10),
    (302, 30, "部门管理", "/organization", "building", 2, 20),
    (303, 30, "角色管理", "/roles", "shield", 2, 30),
    (304, 30, "菜单管理", "/menus", "tree", 2, 40),
    (305, 30, "字典管理", "/dictionaries", "book", 2, 50),
    (306, 30, "操作审计", "/identity-audits", "audit", 2, 60),
    (307, 30, "服务监控", "/services", "monitor", 2, 70),
    (401, 40, "访问密钥", "/api-keys", "key", 2, 10),
    (402, 40, "个人资料", "/security", "profile", 2, 20),
    (208, 20, "预算配置", "/budget-settings", "budget", 2, 25),
    (60, 0, "MCP 管理", "", "plug", 1, 23),
    (601, 60, "MCP 服务", "/mcp/servers", "server", 2, 20),
    (602, 60, "管理审计", "/mcp/audits", "review", 2, 30),
    (603, 60, "调用记录", "/mcp/calls", "calls", 2, 40),
    (90, 0, "Skill管理", "", "skill", 1, 24),
    (100, 0, "Agent管理", "", "agent", 1, 24),
    (106, 90, "Skill配置", "/skills", "skillConfig", 2, 10),
    (902, 90, "操作日志", "/skills/audits", "log", 2, 30),
    (107, 100, "Agent配置", "/agents", "agentConfig", 2, 10),
    (1003, 100, "版本管理", "/agents/versions", "release", 2, 20),
    (1004, 100, "评测管理", "/agents/evaluations", "review", 2, 30),
    (1001, 100, "任务管理", "/agents/tasks", "tasks", 2, 40),
    (80, 0, "集成管理", "", "integration", 1, 32),
    (313, 30, "资源管理", "/resources", "resources", 2, 45),
    (311, 80, "业务连接", "/connections", "link", 2, 10),
    (312, 80, "应用接入", "/client-applications", "application", 2, 20),
]

ROUTES.update({"/resources": "system:resource:manage", "/connections": "connector:read", "/client-applications": "app:read"})

ROUTES.update({"/skills":"skill:read", "/skills/manage":"skill:edit", "/models":"model:read",
    "/employee-keys":"key:manage", "/budget-settings":"budget:manage", "/invocation-settings":"cost:read",
    "/mcp/servers":"mcp:read", "/mcp/audits":"log:metadata:read"})

# 欢迎页快捷入口，仍按数据库菜单及当前能力过滤
WELCOME_ENTRY_MENUS = {30, 60, 80, 90, 100, 102, 105}
