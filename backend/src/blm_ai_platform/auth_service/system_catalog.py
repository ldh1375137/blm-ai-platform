"""系统配置允许绑定的已实现路由和操作，不将数据库内容作为可执行代码"""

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
}
ICONS = ["dashboard", "boxes", "users", "building", "shield", "menu", "book", "audit", "activity", "settings", "key", "clipboard", "chart", "plug"]
DEFAULT_MENUS = [
    (10, 0, "工作空间", "", "dashboard", 1, 10),
    (20, 0, "资源管理", "", "boxes", 1, 20),
    (50, 0, "用量与成本", "", "chart", 1, 25),
    (30, 0, "系统管理", "", "settings", 1, 30),
    (40, 0, "个人中心", "", "users", 1, 40),
    (101, 10, "工作台", "/", "dashboard", 2, 10),
    (105, 10, "Chat 对话", "/chat", "book", 2, 15),
    (102, 10, "模型目录", "/model-catalog", "boxes", 2, 20),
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
    (303, 30, "角色管理", "/roles", "shield", 2, 30),
    (304, 30, "菜单管理", "/menus", "menu", 2, 40),
    (305, 30, "字典管理", "/dictionaries", "book", 2, 50),
    (306, 30, "操作审计", "/identity-audits", "audit", 2, 60),
    (307, 30, "服务监控", "/services", "activity", 2, 70),
    (401, 40, "访问密钥", "/api-keys", "key", 2, 10),
    (402, 40, "个人资料", "/security", "shield", 2, 20),
    (208, 20, "预算配置", "/budget-settings", "settings", 2, 25),
    (60, 0, "MCP 管理", "", "plug", 1, 23),
    (601, 60, "服务登记", "/mcp/servers", "boxes", 2, 20),
    (602, 60, "管理审计", "/mcp/audits", "audit", 2, 30),
    (603, 60, "调用记录", "/mcp/calls", "clipboard", 2, 40),
    (106, 10, "Skill管理", "/skills", "book", 2, 25),
]
