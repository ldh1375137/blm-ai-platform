"""为受限的平台网关复核当前浏览器会话，不签发员工授权"""

import hashlib
import sqlalchemy as sa

from fastapi import APIRouter, Depends, Path, Request, Response
from typing import Annotated
from pydantic import BaseModel, Field

from blm_ai_platform.auth_service.routes import CurrentAccount, Database, SessionStore, UserResponse, load_account, session_key
from blm_ai_platform.auth_service.models import auth_department, auth_role, platform_user
from blm_ai_platform.auth_service.management import user_scope
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.authorization import require_capability, capable
from blm_ai_platform.shared.service_auth import require_service_scope


router = APIRouter(
    prefix="/internal/v1/auth", tags=["internal-auth"],
    dependencies=[Depends(require_service_scope("auth:session:inspect"))],
)

principal_router = APIRouter(
    prefix="/internal/v1/auth", tags=["internal-auth"],
    dependencies=[Depends(require_service_scope("auth:principal:inspect"))],
)


@router.get("/session/skill-roles", summary="管理员通过服务认证读取Skill可授权的启用角色")
async def skill_roles(account: CurrentAccount, session: Database):
    if not account.admin:
        raise AppError(403, "administrator_required", "仅平台管理员可配置Skill授权")
    rows = (await session.execute(sa.select(auth_role.c.id, auth_role.c.name).where(
        auth_role.c.tenant_id == 0, auth_role.c.is_deleted == 0, auth_role.c.status == 1)
        .order_by(auth_role.c.id))).mappings().all()
    return [dict(id=str(row["id"]), name=row["name"]) for row in rows]


@principal_router.get("/users/{user_id}", summary="平台以专用服务范围复核个人Key所属员工，不签发授权")
async def inspect_key_owner(
    user_id: Annotated[int, Path(gt=0, le=2**63 - 1)], session: Database, response: Response, request: Request,
) -> UserResponse:
    account = await load_account(session, platform_user.c.id == user_id, settings=request.app.state.settings)
    if account is None or account.status != 1 or account.credential_status != 1 or account.user_type != 1:
        raise AppError(401, "principal_unavailable", "员工已停用或不存在")
    response.headers["Cache-Control"] = "no-store"
    return UserResponse.from_account(account)


@router.get("/session", summary="受服务认证保护的当前浏览器身份复核")
async def inspect_browser_session(account: CurrentAccount, response: Response) -> UserResponse:
    response.headers["Cache-Control"] = "no-store"
    return UserResponse.from_account(account)


class KeyRevealProof(BaseModel):
    proof: str = Field(min_length=32, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    user_id: int = Field(gt=0, le=2**63 - 1)


class KeyOwnersInput(BaseModel):
    user_ids: list[Annotated[int, Field(gt=0, le=2**63 - 1)]] = Field(min_length=1, max_length=20)


@router.post("/session/key-owners", summary="管理员会话及服务认证后读取当前页密钥所属员工资料")
async def key_owners(body: KeyOwnersInput, account: CurrentAccount, session: Database, response: Response):
    require_capability(account,"key:manage")
    response.headers["Cache-Control"] = "no-store"
    rows = (await session.execute(sa.select(platform_user.c.id, platform_user.c.username,
        platform_user.c.display_name, platform_user.c.status,
        sa.func.coalesce(auth_department.c.name, "").label("department_name"))
        .select_from(platform_user.outerjoin(auth_department,
            (platform_user.c.department_id == auth_department.c.id) & (auth_department.c.tenant_id == 0)
            & (auth_department.c.is_deleted == 0)))
        .where(platform_user.c.tenant_id == 0, platform_user.c.is_deleted == 0,
               platform_user.c.id.in_(body.user_ids),user_scope(account)))).mappings().all()
    return [dict(user_id=str(row["id"]), username=row["username"], display_name=row["display_name"],
                 status=row["status"], department_name=row["department_name"]) for row in rows]


@router.post("/session/key-reveal", summary="一次性消费当前会话和员工绑定的飞书扫码证明", status_code=204)
async def consume_key_reveal(body: KeyRevealProof, account: CurrentAccount, request: Request,
                             redis: SessionStore) -> None:
    proof_key = request.app.state.storage.redis_key("key-reveal-proof:" + hashlib.sha256(body.proof.encode()).hexdigest())
    expected = f"{account.id}:{session_key(request)}"
    if body.user_id != account.id or await redis.getdel(proof_key) != expected:
        raise AppError(403, "key_reveal_verification_required", "飞书扫码验证已失效，请重新扫码")


@router.get("/session/users/{user_id}", summary="服务身份及管理员会话双重校验后复核申请人当前状态")
async def inspect_applicant(
    user_id: Annotated[int, Path(gt=0, le=2**63 - 1)], account: CurrentAccount,
    session: Database, response: Response, request: Request,
) -> UserResponse:
    response.headers["Cache-Control"] = "no-store"
    if not account.admin:
        target=await session.scalar(sa.select(platform_user.c.id).where(user_scope(account),platform_user.c.id==user_id))
        if not target:raise AppError(403,"applicant_scope_denied","目标员工不在管理范围")
    if not any(capable(account,c) for c in ("model:subscription:review","key:manage","budget:manage","business:identity:manage")):
        raise AppError(403,"applicant_scope_denied","没有复核目标员工的能力")
    applicant = await load_account(session, platform_user.c.id == user_id, settings=request.app.state.settings)
    if applicant is None or applicant.status != 1 or applicant.credential_status != 1:
        raise AppError(409, "applicant_unavailable", "申请人已停用或不存在")
    return UserResponse.from_account(applicant)


class BudgetSubjectsInput(BaseModel):
    user_ids: list[Annotated[int, Field(gt=0, le=2**63 - 1)]] = Field(max_length=20)
    department_ids: list[Annotated[int, Field(gt=0, le=2**63 - 1)]] = Field(max_length=20)


@router.post("/session/budget-subjects", summary="管理员会话及服务认证后批量读取预算主体名称")
async def budget_subjects(body: BudgetSubjectsInput, account: CurrentAccount, session: Database, response: Response):
    require_capability(account,"budget:manage")
    response.headers["Cache-Control"] = "no-store"
    result = {"users": {}, "departments": {}}
    for ids, table, column, key in (
        (body.user_ids, platform_user, platform_user.c.display_name, "users"),
        (body.department_ids, auth_department, auth_department.c.name, "departments"),
    ):
        if ids:
            rows = (await session.execute(sa.select(table.c.id, column).where(
                table.c.tenant_id == 0, table.c.is_deleted == 0, table.c.id.in_(ids),
                sa.true() if account.admin else (user_scope(account) if table is platform_user else table.c.id.in_(account.management_department_ids))))).all()
            result[key] = {str(subject_id): name for subject_id, name in rows}
    return result


class UsageUserNamesInput(BaseModel):
    user_ids: list[Annotated[int, Field(gt=0, le=2**63 - 1)]] = Field(min_length=1, max_length=20)


@router.post("/session/usage-user-names", summary="会话及服务认证后按员工资料可见范围读取当前页用量员工名称")
async def usage_user_names(body: UsageUserNamesInput, account: CurrentAccount, session: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    rows = (await session.execute(sa.select(platform_user.c.id, platform_user.c.display_name).where(
        user_scope(account), platform_user.c.id.in_(body.user_ids)))).all()
    return {str(user_id): name for user_id, name in rows}
