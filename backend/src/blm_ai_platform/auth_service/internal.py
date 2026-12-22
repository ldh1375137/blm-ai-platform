"""为受限的平台网关复核当前浏览器会话，不签发员工授权"""

from fastapi import APIRouter, Depends, Path, Request, Response
from typing import Annotated

from blm_ai_platform.auth_service.routes import CurrentAccount, Database, UserResponse, load_account
from blm_ai_platform.auth_service.models import platform_user
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.service_auth import require_service_scope


router = APIRouter(
    prefix="/internal/v1/auth", tags=["internal-auth"],
    dependencies=[Depends(require_service_scope("auth:session:inspect"))],
)

principal_router = APIRouter(
    prefix="/internal/v1/auth", tags=["internal-auth"],
    dependencies=[Depends(require_service_scope("auth:principal:inspect"))],
)


@principal_router.get("/users/{user_id}", summary="平台以专用服务范围复核个人Key所属员工，不签发授权")
async def inspect_key_owner(
    user_id: Annotated[int, Path(gt=0, le=2**63 - 1)], session: Database, response: Response, request: Request,
) -> UserResponse:
    account = await load_account(session, platform_user.c.id == user_id, settings=request.app.state.settings)
    if account is None or account.status != 1 or account.credential_status != 1:
        raise AppError(401, "principal_unavailable", "员工已停用或不存在")
    response.headers["Cache-Control"] = "no-store"
    return UserResponse.from_account(account)


@router.get("/session", summary="受服务认证保护的当前浏览器身份复核")
async def inspect_browser_session(account: CurrentAccount, response: Response) -> UserResponse:
    response.headers["Cache-Control"] = "no-store"
    return UserResponse.from_account(account)


@router.get("/session/users/{user_id}", summary="服务身份及管理员会话双重校验后复核申请人当前状态")
async def inspect_applicant(
    user_id: Annotated[int, Path(gt=0, le=2**63 - 1)], account: CurrentAccount,
    session: Database, response: Response, request: Request,
) -> UserResponse:
    response.headers["Cache-Control"] = "no-store"
    if not account.admin:
        raise AppError(403, "administrator_required", "仅平台管理员可复核申请人")
    applicant = await load_account(session, platform_user.c.id == user_id, settings=request.app.state.settings)
    if applicant is None or applicant.status != 1 or applicant.credential_status != 1:
        raise AppError(409, "applicant_unavailable", "申请人已停用或不存在")
    return UserResponse.from_account(applicant)
