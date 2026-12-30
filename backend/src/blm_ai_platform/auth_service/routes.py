"""本地密码与飞书登录共用可撤销会话及身份复核"""

import hashlib
import re
import secrets
from collections.abc import AsyncIterator
from typing import Annotated

import anyio
import sqlalchemy as sa
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field, SecretStr
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from blm_ai_platform.auth_service.models import auth_department, auth_role, auth_user_department, feishu_identity, local_credential, platform_user
from blm_ai_platform.auth_service.passwords import hash_password, verify_password
from blm_ai_platform.auth_service.schemas import LoginInput, PasswordInput
from blm_ai_platform.auth_service.permissions import audit_change, load_access, modification
from blm_ai_platform.shared.browser_auth import BrowserPrincipal, protect_browser_request, session_cookie_name
from blm_ai_platform.shared.db.dependencies import get_db_session
from blm_ai_platform.shared.errors import AppError


password_workers = anyio.CapacityLimiter(4)


class Account(BaseModel):
    """认证服务内部的员工及中台权限快照"""

    id: int
    username: str
    display_name: str
    status: int
    admin: bool
    password_hash: SecretStr = Field(default=SecretStr(""), repr=False)
    local_status: int = 0
    credential_status: int
    session_version: int
    department_id: int
    role_ids: list[int]
    permissions: list[str]
    managed_department_ids: list[int]
    management_user_ids: list[int] = []
    management_department_ids: list[int] = []
    resource_access: list[dict] = Field(default_factory=list)
    log_access: list[dict] = Field(default_factory=list)
    permission_sources: list[dict] = Field(default_factory=list)
    environment: int = 1
    user_type: int = 1


class UserResponse(BrowserPrincipal):
    """用户标识以字符串返回，避免浏览器整数精度丢失"""

    @classmethod
    def from_account(cls, account: Account) -> "UserResponse":
        return cls(
            id=str(account.id), username=account.username, display_name=account.display_name, admin=account.admin,
            department_id=str(account.department_id), role_ids=account.role_ids, permissions=account.permissions,
            managed_department_ids=[str(value) for value in account.managed_department_ids],
            management_user_ids=account.management_user_ids, management_department_ids=account.management_department_ids,
            resource_access=account.resource_access, log_access=account.log_access,
            permission_sources=account.permission_sources, user_type=account.user_type, environment=account.environment,
        )


router = APIRouter(prefix="/api/v1", tags=["session-auth"], dependencies=[Depends(protect_browser_request)])


async def get_redis(request: Request) -> AsyncIterator[Redis]:
    """会话存储不可用时拒绝认证，不回退为无状态登录"""
    redis = request.app.state.storage.redis
    if redis is None:
        raise AppError(503, "session_store_unavailable", "登录会话存储尚未配置")
    try:
        yield redis
    except RedisError:
        raise AppError(503, "session_store_unavailable", "登录会话存储暂不可用") from None


Database = Annotated[AsyncSession, Depends(get_db_session)]
SessionStore = Annotated[Redis, Depends(get_redis)]


def cookie_name(request: Request) -> str:
    return session_cookie_name(request.app.state.settings.environment)


def session_key(request: Request) -> str | None:
    token = request.cookies.get(cookie_name(request), "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return None
    return request.app.state.storage.redis_key("session:" + hashlib.sha256(token.encode()).hexdigest())


async def load_account(session: AsyncSession, condition, *, settings=None) -> Account | None:
    """复核飞书或历史本地凭据，统一使用主账号会话版本"""
    binding = (platform_user.c.id == feishu_identity.c.user_id) & (feishu_identity.c.tenant_id == 0) & (feishu_identity.c.is_deleted == 0)
    if settings is not None:
        binding &= (feishu_identity.c.app_id == settings.feishu_app_id) & (feishu_identity.c.tenant_key == settings.feishu_tenant_key)
    row = (await session.execute(
        sa.select(platform_user.c.id, platform_user.c.username, platform_user.c.display_name, platform_user.c.user_type,
                  platform_user.c.status, sa.func.coalesce(feishu_identity.c.status, local_credential.c.status, 0).label("credential_status"),
                  sa.func.coalesce(local_credential.c.password_hash, "").label("password_hash"),
                  sa.func.coalesce(local_credential.c.status, 0).label("local_status"),
                  platform_user.c.session_version, platform_user.c.department_id)
        .select_from(platform_user.outerjoin(feishu_identity, binding).outerjoin(local_credential,
            (platform_user.c.id == local_credential.c.user_id) & (local_credential.c.tenant_id == 0) & (local_credential.c.is_deleted == 0)))
        .where(condition, platform_user.c.tenant_id == 0, platform_user.c.is_deleted == 0)
    )).mappings().one_or_none()
    if row is None:
        return None
    access = await load_access(session, row["id"], {"local":1,"test":2,"production":3}[settings.environment] if settings else 1)
    return Account.model_validate({**row, **access.model_dump(), "admin": 4 in access.role_ids, "environment": {"local":1,"test":2,"production":3}[settings.environment] if settings else 1})


async def current_account(request: Request, session: Database, redis: SessionStore) -> Account:
    """每次复核员工、身份关联及统一会话版本，权限变更后旧会话失效"""
    key = session_key(request)
    value = await redis.get(key) if key else None
    if not value:
        raise AppError(401, "login_required", "请先登录或重新登录")
    user_id, version = value.split(":")
    account = await load_account(session, platform_user.c.id == int(user_id), settings=request.app.state.settings)
    if account is None or account.user_type != 1 or account.status != 1 or account.credential_status != 1 or account.session_version != int(version):
        await redis.delete(key)
        raise AppError(401, "login_required", "请先登录或重新登录")
    return account


CurrentAccount = Annotated[Account, Depends(current_account)]


async def establish_session(request: Request, response: Response, redis: Redis, account: Account) -> None:
    """认证成功后轮换会话标识，复用现有服务间会话校验契约"""
    token = secrets.token_urlsafe(32)
    key = request.app.state.storage.redis_key("session:" + hashlib.sha256(token.encode()).hexdigest())
    ttl = request.app.state.settings.login_session_ttl_seconds
    old_key = session_key(request)
    async with redis.pipeline(transaction=True) as pipeline:
        if old_key:
            pipeline.delete(old_key)
        pipeline.set(key, f"{account.id}:{account.session_version}", ex=ttl)
        await pipeline.execute()
    response.set_cookie(cookie_name(request), token, max_age=ttl, httponly=True, samesite="strict", path="/",
                        secure=request.app.state.settings.environment == "production")


async def limit_login(request: Request, redis: Redis, username: str | None = None) -> None:
    """按直连地址及本地账号限制登录频率，不信任外部传入的转发IP"""
    address = request.client.host if request.client else "unknown"
    limits = [("address", address, 60, 60)]
    if username is not None:
        limits.append(("account", username, 10, 900))
    for category, identity, limit, seconds in limits:
        key = request.app.state.storage.redis_key(
            f"login-limit:{category}:" + hashlib.sha256(identity.encode()).hexdigest(),
        )
        async with redis.pipeline(transaction=True) as pipeline:
            pipeline.incr(key)
            pipeline.expire(key, seconds)
            attempts, _ = await pipeline.execute()
        if attempts > limit:
            raise AppError(429, "login_rate_limited", "登录尝试过于频繁，请稍后重试")


@router.get("/me", summary="读取当前有效登录员工")
async def me(account: CurrentAccount) -> UserResponse:
    return UserResponse.from_account(account)


@router.get("/me/profile", summary="读取本人员工资料、所属部门及有效角色")
async def profile(account: CurrentAccount, session: Database, request: Request):
    membership = sa.select(auth_user_department.c.department_id).where(
        auth_user_department.c.user_id == account.id, auth_user_department.c.tenant_id == 0,
        auth_user_department.c.is_deleted == 0,
    )
    departments = (await session.execute(sa.select(auth_department.c.id, auth_department.c.name, auth_department.c.status).where(
        auth_department.c.tenant_id == 0, auth_department.c.is_deleted == 0,
        sa.or_(auth_department.c.id.in_(membership), auth_department.c.id == account.department_id),
        auth_department.c.id != 0,
    ).order_by(auth_department.c.id))).mappings().all()
    roles = (await session.execute(sa.select(auth_role.c.id, auth_role.c.name).where(
        auth_role.c.tenant_id == 0, auth_role.c.is_deleted == 0, auth_role.c.status == 1,
        auth_role.c.id.in_(account.role_ids),
    ).order_by(auth_role.c.id))).mappings().all()
    settings = request.app.state.settings
    feishu_enabled = await session.scalar(sa.select(feishu_identity.c.id).where(
        feishu_identity.c.user_id == account.id, feishu_identity.c.tenant_id == 0,
        feishu_identity.c.is_deleted == 0, feishu_identity.c.status == 1,
        feishu_identity.c.app_id == settings.feishu_app_id,
        feishu_identity.c.tenant_key == settings.feishu_tenant_key,
    ))
    local_exists = await session.scalar(sa.select(local_credential.c.id).where(local_credential.c.user_id == account.id))
    password_available = account.local_status == 1 or (bool(feishu_enabled) and local_exists is None)
    return {
        "id": str(account.id), "username": account.username, "display_name": account.display_name,
        "status": account.status,
        "departments": [{"id": str(row["id"]), "name": row["name"], "status": row["status"],
                         "primary": row["id"] == account.department_id} for row in departments],
        "roles": [{"id": row["id"], "name": row["name"]} for row in roles],
        "login_methods": (["账号密码"] if password_available else []) + (["企业飞书"] if feishu_enabled else []),
    }


@router.post("/auth/logout", summary="退出当前会话", status_code=204)
async def logout(request: Request, response: Response, redis: SessionStore) -> None:
    key = session_key(request)
    if key:
        await redis.delete(key)
    response.delete_cookie(cookie_name(request), path="/", httponly=True, samesite="strict",
                           secure=request.app.state.settings.environment == "production")


async def password_matches(password: str, account: Account | None) -> bool:
    """哈希工作限制并发并移出事件循环，不存在本地密码时仍执行同成本操作"""
    if account is None or not account.password_hash.get_secret_value():
        await anyio.to_thread.run_sync(hash_password, password, limiter=password_workers)
        return False
    return await anyio.to_thread.run_sync(
        verify_password, password, account.password_hash.get_secret_value(), limiter=password_workers,
    )


async def local_password_account(session: AsyncSession, account: Account | None, password: str) -> Account | None:
    """锁定本人凭据；有效飞书员工首次使用同名密码时初始化摘要，不覆盖已有凭据"""
    if account is None or account.status != 1 or account.credential_status != 1:
        return account
    current = (await session.execute(sa.select(platform_user.c.status, platform_user.c.session_version).where(
        platform_user.c.id == account.id, platform_user.c.tenant_id == 0, platform_user.c.is_deleted == 0,
    ).with_for_update())).mappings().one_or_none()
    if current is None or current["status"] != 1 or current["session_version"] != account.session_version:
        return None
    credential = (await session.execute(sa.select(local_credential).where(
        local_credential.c.user_id == account.id,
    ).with_for_update())).mappings().one_or_none()
    if credential is not None:
        return account.model_copy(update={
            "password_hash": SecretStr(credential["password_hash"]),
            "local_status": credential["status"] if credential["tenant_id"] == 0 and not credential["is_deleted"] else 0,
        })
    if not secrets.compare_digest(password.encode("utf-8"), account.username.encode("utf-8")):
        return account
    digest = await anyio.to_thread.run_sync(hash_password, password, limiter=password_workers)
    await session.execute(local_credential.insert().values(
        id=secrets.randbelow(2**63 - 1) + 1, user_id=account.id, password_hash=digest, status=1,
        create_user_id=account.id, create_user_name=account.username,
        modify_user_id=account.id, modify_user_name=account.username,
    ))
    await audit_change(session, account, "auth:password:initialize", account.id, {"source": "feishu_default"})
    return account.model_copy(update={"password_hash": SecretStr(digest), "local_status": 1})


@router.post("/auth/local/login", summary="本地账号登录，使用HttpOnly Cookie保存会话")
async def login(body: LoginInput, request: Request, response: Response, session: Database, redis: SessionStore) -> UserResponse:
    await limit_login(request, redis, body.username)
    account = await load_account(session, platform_user.c.username == body.username, settings=request.app.state.settings)
    account = await local_password_account(session, account, body.password.get_secret_value())
    valid = await password_matches(body.password.get_secret_value(), account)
    if not valid or account is None or account.status != 1 or account.credential_status != 1 or account.local_status != 1:
        raise AppError(401, "invalid_credentials", "账号或密码错误，或账号不可用")
    await session.commit()
    await establish_session(request, response, redis, account)
    return UserResponse.from_account(account)


@router.post("/auth/local/password", summary="本人修改密码，保留当前会话并使其他旧会话失效", status_code=204)
async def change_password(body: PasswordInput, account: CurrentAccount, request: Request, response: Response,
                          session: Database, redis: SessionStore) -> None:
    await limit_login(request, redis, account.username)
    current = await local_password_account(session, account, body.current_password.get_secret_value())
    valid = await password_matches(body.current_password.get_secret_value(), current)
    if current is None or current.session_version != account.session_version:
        raise AppError(409, "account_changed", "账号状态已变化，请重新登录")
    if not valid or current.local_status != 1:
        raise AppError(400, "invalid_current_password", "原密码不正确或密码登录已停用")
    digest = await anyio.to_thread.run_sync(hash_password, body.new_password.get_secret_value(), limiter=password_workers)
    await session.execute(local_credential.update().where(
        local_credential.c.user_id == account.id, local_credential.c.tenant_id == 0, local_credential.c.is_deleted == 0,
    ).values(password_hash=digest, password_changed_at=sa.func.utc_timestamp(),
             session_version=local_credential.c.session_version + 1,
             lock_version=local_credential.c.lock_version + 1, **modification(account)))
    await session.execute(platform_user.update().where(platform_user.c.id == account.id).values(
        session_version=platform_user.c.session_version + 1, lock_version=platform_user.c.lock_version + 1,
        **modification(account)))
    await audit_change(session, account, "auth:password:change", account.id, {"other_sessions_revoked": True})
    await session.commit()
    await establish_session(request, response, redis, account.model_copy(update={"session_version": account.session_version + 1}))
