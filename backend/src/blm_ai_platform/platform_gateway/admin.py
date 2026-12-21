"""模型管理员身份由认证服务实时复核，网关不读取账号表"""

import re

from fastapi import Request
from pydantic import SecretStr

from blm_ai_platform.shared.browser_auth import BrowserPrincipal, session_cookie_name
from blm_ai_platform.shared.errors import AppError

async def require_browser_principal(request: Request) -> BrowserPrincipal:
    """由认证服务实时复核员工会话，网关不直接读取认证表"""
    value = request.cookies.get(session_cookie_name(request.app.state.settings.environment), "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", value):
        raise AppError(401, "login_required", "请先登录或重新登录")
    return await request.app.state.internal_client.get_browser_principal(SecretStr(value))


async def require_model_admin(request: Request) -> BrowserPrincipal:
    """由认证服务实时复核管理员身份，网关不直接读取认证表"""
    principal = await require_browser_principal(request)
    if not principal.admin:
        raise AppError(403, "model_admin_required", "仅平台管理员可管理模型、使用审批与授权")
    return principal
