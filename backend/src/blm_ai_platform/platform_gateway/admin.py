"""模型管理员身份由认证服务实时复核，网关不读取账号表"""

import re

from fastapi import Request
from pydantic import SecretStr

from blm_ai_platform.shared.browser_auth import BrowserPrincipal, session_cookie_name
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.authorization import require_capability

async def require_browser_principal(request: Request) -> BrowserPrincipal:
    """由认证服务实时复核员工会话，网关不直接读取认证表"""
    value = request.cookies.get(session_cookie_name(request.app.state.settings.environment), "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", value):
        raise AppError(401, "login_required", "请先登录或重新登录")
    return await request.app.state.internal_client.get_browser_principal(SecretStr(value))


async def require_model_admin(request: Request) -> BrowserPrincipal:
    """由认证服务实时复核管理员身份，网关不直接读取认证表"""
    principal = await require_browser_principal(request)
    path = request.url.path
    if "model-applications" in path or "model-grants" in path:
        code = "model:subscription:review"
    elif "budget" in path or "prices" in path or "reconcile" in path:
        code = "budget:manage"
    elif "model-usage" in path:
        code = "cost:read"
    elif "virtual-key" in path:
        code = "key:manage"
    elif "publish" in path or "model-products" in path and request.method != "GET":
        code = "model:publish"
    else:
        code = "model:read" if request.method == "GET" else "model:edit"
    require_capability(principal, code)
    return principal
