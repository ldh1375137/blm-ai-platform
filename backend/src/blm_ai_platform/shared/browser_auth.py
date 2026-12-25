"""浏览器身份契约与两个服务共用的同源请求保护"""

from typing import Annotated

from fastapi import Header, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from blm_ai_platform.shared.errors import AppError


class BrowserPrincipal(BaseModel):
    """由认证服务复核后的员工身份，不接受客户端身份头替代"""

    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    id: str
    username: str
    display_name: str
    admin: bool
    department_id: str = "0"
    role_ids: list[int] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    managed_department_ids: list[str] = Field(default_factory=list)
    management_user_ids: list[int] = []
    management_department_ids: list[int] = []
    resource_access: list[dict] = Field(default_factory=list)
    log_access: list[dict] = Field(default_factory=list)
    environment: int = 1
    user_type: int = 1
    permission_sources: list[dict] = Field(default_factory=list)


def session_cookie_name(environment: str) -> str:
    return "__Host-blm_session" if environment == "production" else "blm_session"


async def protect_browser_request(
    request: Request, response: Response,
    x_requested_with: Annotated[str | None, Header(description="写请求固定为 XMLHttpRequest")] = None,
) -> None:
    """写请求要求自定义头并检查来源，禁止跨站表单触发登录或账号修改"""
    response.headers["Cache-Control"] = "no-store"
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    origin = request.headers.get("origin")
    expected_origin = f"{request.url.scheme}://{request.url.netloc}"
    if x_requested_with != "XMLHttpRequest" or (origin and origin != expected_origin):
        raise AppError(403, "invalid_request_origin", "请通过同源客户端并携带 X-Requested-With 请求头")
