"""本地账号登录、可撤销会话与管理员账号维护"""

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
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from blm_ai_platform.auth_service.models import insert_local_account, local_credential, platform_user
from blm_ai_platform.auth_service.passwords import hash_password, verify_password
from blm_ai_platform.auth_service.permissions import audit_change, load_access, lock_admin
from blm_ai_platform.auth_service.schemas import CreateAccountInput, LoginInput, PasswordInput
from blm_ai_platform.shared.browser_auth import BrowserPrincipal, protect_browser_request, session_cookie_name
from blm_ai_platform.shared.db.dependencies import get_db_session
from blm_ai_platform.shared.errors import AppError


password_workers = anyio.CapacityLimiter(4)


class Account(BaseModel):
    """只在认证服务内部使用的数据库账号快照"""

    id: int
    username: str
    display_name: str
    status: int
    admin: bool
    password_hash: SecretStr = Field(repr=False)
    credential_status: int
    session_version: int
    department_id: int
    role_ids: list[int]
    permissions: list[str]
    managed_department_ids: list[int]


class UserResponse(BrowserPrincipal):
    """用户标识以字符串返回，避免浏览器整数精度丢失"""

    @classmethod
    def from_account(cls, account: Account) -> "UserResponse":
        return cls(
            id=str(account.id), username=account.username, display_name=account.display_name, admin=account.admin,
            department_id=str(account.department_id), role_ids=account.role_ids, permissions=account.permissions,
            managed_department_ids=[str(value) for value in account.managed_department_ids],
        )


router = APIRouter(prefix="/api/v1", tags=["local-auth"], dependencies=[Depends(protect_browser_request)])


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


async def load_account(session: AsyncSession, condition) -> Account | None:
    """主账号与凭据均未删除时才返回身份，状态由调用方校验"""
    row = (await session.execute(
        sa.select(platform_user.c.id, platform_user.c.username, platform_user.c.display_name,
                  platform_user.c.status, platform_user.c.admin, local_credential.c.password_hash,
                  local_credential.c.status.label("credential_status"), local_credential.c.session_version,
                  platform_user.c.department_id)
        .select_from(platform_user.join(local_credential, platform_user.c.id == local_credential.c.user_id))
        .where(condition, platform_user.c.tenant_id == 0, local_credential.c.tenant_id == 0,
               platform_user.c.is_deleted == 0, local_credential.c.is_deleted == 0)
    )).mappings().one_or_none()
    if row is None:
        return None
    access = await load_access(session, row["id"])
    return Account.model_validate({**row, **access.model_dump(), "admin": 4 in access.role_ids})


async def current_account(request: Request, session: Database, redis: SessionStore) -> Account:
    """每次复核员工、凭据状态和会话版本，停用或改密后旧会话不能继续使用"""
    key = session_key(request)
    value = await redis.get(key) if key else None
    if not value:
        raise AppError(401, "login_required", "请先登录或重新登录")
    user_id, version = value.split(":")
    account = await load_account(session, platform_user.c.id == int(user_id))
    if account is None or account.status != 1 or account.credential_status != 1 or account.session_version != int(version):
        await redis.delete(key)
        raise AppError(401, "login_required", "请先登录或重新登录")
    return account


CurrentAccount = Annotated[Account, Depends(current_account)]


async def password_matches(password: str, account: Account | None) -> bool:
    """哈希工作限制并发并移出事件循环，账号不存在时仍执行一次同成本操作"""
    if account is None:
        await anyio.to_thread.run_sync(hash_password, password, limiter=password_workers)
        return False
    return await anyio.to_thread.run_sync(
        verify_password, password, account.password_hash.get_secret_value(), limiter=password_workers,
    )


async def limit_login(request: Request, redis: Redis, username: str) -> None:
    """账号和直连地址分别限速，不信任外部传入的转发IP"""
    address = request.client.host if request.client else "unknown"
    for category, identity, limit, seconds in (("account", username, 10, 900), ("address", address, 60, 60)):
        key = request.app.state.storage.redis_key(
            f"login-limit:{category}:" + hashlib.sha256(identity.encode()).hexdigest(),
        )
        async with redis.pipeline(transaction=True) as pipeline:
            pipeline.incr(key)
            pipeline.expire(key, seconds)
            attempts, _ = await pipeline.execute()
        if attempts > limit:
            raise AppError(429, "login_rate_limited", "登录尝试过于频繁，请稍后重试")


@router.post("/auth/local/login", summary="本地账号登录，使用 HttpOnly Cookie 保存会话")
async def login(body: LoginInput, request: Request, response: Response, session: Database, redis: SessionStore) -> UserResponse:
    await limit_login(request, redis, body.username)
    account = await load_account(session, platform_user.c.username == body.username)
    valid = await password_matches(body.password.get_secret_value(), account)
    if not valid or account is None or account.status != 1 or account.credential_status != 1:
        raise AppError(401, "invalid_credentials", "账号或密码错误，或账号不可用")
    token = secrets.token_urlsafe(32)
    key = request.app.state.storage.redis_key("session:" + hashlib.sha256(token.encode()).hexdigest())
    ttl = request.app.state.settings.login_session_ttl_seconds
    old_key = session_key(request)
    async with redis.pipeline(transaction=True) as pipeline:
        if old_key:
            pipeline.delete(old_key)
        pipeline.set(key, f"{account.id}:{account.session_version}", ex=ttl)
        await pipeline.execute()
    response.set_cookie(
        cookie_name(request), token, max_age=ttl, httponly=True, samesite="strict", path="/",
        secure=request.app.state.settings.environment == "production",
    )
    return UserResponse.from_account(account)


@router.get("/me", summary="读取当前有效登录员工")
async def me(account: CurrentAccount) -> UserResponse:
    return UserResponse.from_account(account)


@router.post("/auth/logout", summary="退出当前会话", status_code=204)
async def logout(request: Request, response: Response, redis: SessionStore) -> None:
    key = session_key(request)
    if key:
        await redis.delete(key)
    response.delete_cookie(
        cookie_name(request), path="/", httponly=True, samesite="strict",
        secure=request.app.state.settings.environment == "production",
    )


@router.post("/auth/local/password", summary="本人修改密码并使全部旧会话失效", status_code=204)
async def change_password(
    body: PasswordInput, request: Request, response: Response,
    account: CurrentAccount, session: Database, redis: SessionStore,
) -> None:
    await limit_login(request, redis, account.username)
    if not await password_matches(body.current_password.get_secret_value(), account):
        raise AppError(401, "invalid_credentials", "当前密码错误")
    password_hash = await anyio.to_thread.run_sync(
        hash_password, body.new_password.get_secret_value(), limiter=password_workers,
    )
    result = await session.execute(local_credential.update().where(
        local_credential.c.user_id == account.id, local_credential.c.session_version == account.session_version,
    ).values(
        password_hash=password_hash, session_version=local_credential.c.session_version + 1,
        password_changed_at=sa.func.utc_timestamp(), modify_date=sa.func.utc_timestamp(),
        modify_user_id=account.id, modify_user_name=account.username,
        lock_version=local_credential.c.lock_version + 1,
    ))
    if result.rowcount != 1:
        raise AppError(409, "credential_changed", "凭据已变更，请重新登录")
    await session.commit()
    await logout(request, response, redis)


@router.post("/users", summary="管理员创建普通本地账号", status_code=201)
async def create_account(body: CreateAccountInput, account: CurrentAccount, session: Database) -> UserResponse:
    if not account.admin:
        raise AppError(403, "admin_required", "仅管理员可以创建账号")
    password_hash = await anyio.to_thread.run_sync(
        hash_password, body.password.get_secret_value(), limiter=password_workers,
    )
    await lock_admin(session, account)
    try:
        user_id = await insert_local_account(
            session, body.username, body.display_name, password_hash, actor_id=account.id, actor_name=account.username,
        )
        await audit_change(session, account, "user:create", user_id, {"role_ids": [1]})
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise AppError(409, "account_conflict", "账号已存在或账号数据冲突") from None
    return UserResponse(
        id=str(user_id), username=body.username, display_name=body.display_name, admin=False,
        role_ids=[1], permissions=["department:read", "user:read"],
    )
