"""为受限的平台网关复核当前浏览器会话，不签发员工授权"""

from fastapi import APIRouter, Depends, Response

from blm_ai_platform.auth_service.routes import CurrentAccount, UserResponse
from blm_ai_platform.shared.service_auth import require_service_scope


router = APIRouter(
    prefix="/internal/v1/auth", tags=["internal-auth"],
    dependencies=[Depends(require_service_scope("auth:session:inspect"))],
)


@router.get("/session", summary="受服务认证保护的当前浏览器身份复核")
async def inspect_browser_session(account: CurrentAccount, response: Response) -> UserResponse:
    response.headers["Cache-Control"] = "no-store"
    return UserResponse.from_account(account)
