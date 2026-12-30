"""固定能力与对象动作判定，身份和授权数据仅取认证服务返回值"""

from blm_ai_platform.shared.errors import AppError


def matches(grants, code):
    return code in grants or "*" in grants or code.split(":", 1)[0] + ":*" in grants


def capable(actor, code):
    return matches(actor.permissions, code)


def require_capability(actor, code):
    if not capable(actor, code):
        raise AppError(403, "permission_denied", "当前账号没有此操作权限")


def resource_allowed(actor, resource_type, resource_id, action, environment=None):
    if resource_type in {"model","agent","skill","mcp_server","tool"}:
        if getattr(actor, "admin", False):
            return True
        if resource_type in {"agent","mcp_server"} and action in {"edit","approve","publish"}:
            return capable(actor, ("agent" if resource_type=="agent" else "mcp") + ":" + action)
        if resource_type == "agent" and action == "view" and capable(actor, "agent:edit"):
            return True
        if resource_type == "mcp_server" and action == "view":
            return capable(actor, "mcp:read")
    if resource_type == "connector" and action == "use_credential" and getattr(actor, "admin", False):
        return True
    return any(item["resource_type"] == resource_type and str(item["resource_id"]) == str(resource_id)
        and item["action"] == action and item["environment"] == (environment or actor.environment) for item in actor.resource_access)


def require_resource(actor, resource_type, resource_id, action, environment=None):
    if not resource_allowed(actor, resource_type, resource_id, action, environment):
        raise AppError(403, "resource_access_denied", "没有目标资源的此项操作授权")


def environment_id(settings):
    return {"local": 1, "test": 2, "production": 3}[settings.environment]


def log_users(actor,kind):
    return {str(v) for scope in actor.log_access if scope["data_kind"]==kind for v in scope.get("users",[])}


def log_allowed(actor,kind,user_id,department_id=None):
    if str(user_id)==str(actor.id):return True
    if not capable(actor,"cost:read" if kind=="cost" else "log:"+kind+":read"):return False
    return any(scope["data_kind"]==kind and ("*" in scope.get("users",[]) or str(user_id) in scope.get("users",[]) or
        department_id is not None and str(department_id) in scope.get("departments",[])) for scope in actor.log_access)
