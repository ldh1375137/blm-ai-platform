"""显式同意后托管 AMS 登录凭据，后台与工具调用共用同一续期流程。"""

import asyncio
import base64
import json
import logging
import re
import secrets
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import sqlalchemy as sa
from cryptography.fernet import InvalidToken
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from pydantic import SecretStr

from blm_ai_platform.mcp_gateway.business_sessions import (
    authorized_token, check_identity, revoke_session, save_session, selection_key,
    session_status, session_storage, site,
)
from blm_ai_platform.mcp_gateway.models import audit, business_credential as credentials, business_scope
from blm_ai_platform.mcp_gateway.wms_database import account_summaries, source_settings
from blm_ai_platform.platform_gateway.access import common_filter
from blm_ai_platform.platform_gateway.credentials import credential_cipher
from blm_ai_platform.shared.business_http import api_request
from blm_ai_platform.shared.errors import AppError

logger = logging.getLogger(__name__)
IDLE = timedelta(days=7)
employee = sa.table("sys_user", *(sa.column(k) for k in ("id", "tenant_id", "status", "is_deleted")))


def now():
    return datetime.now(UTC).replace(tzinfo=None, microsecond=0)


def schedule(lifetime):
    # 短期授权最多提前半个周期，避免持续重复登录。
    return now() + timedelta(seconds=max(1, lifetime - min(1800, lifetime // 2)))


def password_cipher(request):
    try:
        return credential_cipher(request.app.state.settings.business_password_master_key)
    except AppError:
        raise AppError(503, "renewal_key_missing", "自动续期密钥未配置，请联系管理员") from None


def seal(request, scope, password):
    payload = [str(scope["user_id"]), scope["binding"]["id"], scope["version"], scope["source_digest"],
               password.get_secret_value()]
    return password_cipher(request).encrypt(json.dumps(payload).encode()).decode()


def unseal(request, scope, ciphertext):
    try:
        payload = json.loads(password_cipher(request).decrypt(ciphertext.encode()))
        if payload[:4] != [str(scope["user_id"]), scope["binding"]["id"], scope["version"], scope["source_digest"]]:
            raise ValueError()
        return SecretStr(payload[4])
    except (InvalidToken, ValueError, TypeError, IndexError):
        raise AppError(403, "renewal_invalid", "托管授权已失效，请重新授权") from None


@asynccontextmanager
async def login_lock(request, scope):
    key = request.app.state.storage.redis_key(f"business-login:{scope['source_digest']}:{scope['binding']['id']}")
    lock = session_storage(request).lock(key, timeout=120, blocking_timeout=5)
    if not await lock.acquire():
        raise AppError(409, "business_login_busy", "业务账号正在授权，请稍后重试")
    try:
        yield
    finally:
        await lock.release()


async def authenticate(request, scope, password, user_agent="BLM-AI/BusinessRenewal"):
    accounts = await account_summaries(request.app.state.settings, {int(scope["binding"]["id"])}, scope["source_digest"])
    account = accounts.get(scope["binding"]["id"])
    if not account or not account["active"]:
        raise AppError(403, "business_binding_required", "绑定业务账号已不可用，请联系管理员核对")
    # 沿用业务前端公开的密码传输编码，与AMS现有PasswordUtils保持互通
    padder = padding.PKCS7(128).padder()
    padded = padder.update(password.get_secret_value().encode("utf-8")) + padder.finalize()
    encryptor = Cipher(algorithms.AES(b"GQGYl8Xx8mefGx9pQkmdfV76Row7jIYu"), modes.ECB()).encryptor()
    encoded_password = base64.b64encode(encryptor.update(padded) + encryptor.finalize()).decode("ascii")
    if len(encoded_password) > 50:
        raise AppError(422, "business_password_too_long", "密码长度超出业务登录接口支持范围")
    data = await api_request(request.app.state.mcp_http, request.app.state.settings, site, None,
        "/wms/user/login", method="POST", parameters=dict(username=account["username"],
            password=encoded_password, device="API"), user_agent=user_agent,
        rejection_message="业务登录失败，请核对密码；如账号触发图形验证码，请先在业务系统完成验证后重试")
    expires = data.get("expireIn") if isinstance(data, dict) else None
    if isinstance(expires, str) and re.fullmatch(r"-?[0-9]{1,12}", expires):
        expires = int(expires)
    if (not isinstance(data, dict) or data.get("mfaRequired") is True or not isinstance(data.get("accessToken"), str)
        or not re.fullmatch(r"[\x21-\x7e]{1,8192}", data["accessToken"])
        or str(data.get("tokenPrefix", "")).strip().lower() != "bearer" or type(expires) is not int):
        raise AppError(502, "business_authorization_response_invalid", "业务登录接口返回格式异常，未保存授权")
    token = SecretStr("Bearer " + data["accessToken"])
    lifetime = expires if expires != -1 else 28800
    if lifetime <= 0 or lifetime > 315360000:
        raise AppError(403, "business_authorization_expired", "业务登录Token已失效，请重新授权")
    await check_identity(request, token, scope)
    return token, lifetime


async def read_row(db, user_id):
    return (await db.execute(sa.select(credentials).where(
        credentials.c.user_id == int(user_id)))).mappings().one_or_none()


async def clear(db, user_id):
    await db.execute(credentials.delete().where(credentials.c.user_id == int(user_id)))


async def store_consent(db, request, actor, scope, password, lifetime):
    await clear(db, actor.id)
    if password is not None:
        await db.execute(credentials.insert().values(user_id=int(actor.id),
            business_user_id=int(scope["binding"]["id"]), binding_version=scope["version"],
            source_digest=scope["source_digest"], credential_ciphertext=seal(request, scope, password),
            auto_renew=True, status="active", last_used_time=now(), next_renew_time=schedule(lifetime),
            expires_at=now() + timedelta(seconds=lifetime), lock_version=secrets.randbits(62) + 1))


async def renewal_info(db, request, actor):
    row = await read_row(db, actor.id)
    return dict(available=bool(request.app.state.settings.business_password_master_key),
        enabled=bool(row and row["auto_renew"]), status=row["status"] if row else "off",
        reason=row["failure_reason"] if row else "",
        last=int(row["last_renew_time"].replace(tzinfo=UTC).timestamp()) if row and row["last_renew_time"] else None)


def same_row(row):
    return sa.and_(credentials.c.user_id == row["user_id"], credentials.c.lock_version == row["lock_version"])


async def record(db, row, status, reason=""):
    await db.execute(audit.insert().values(id=secrets.randbelow(2**63-1)+1, request_id=uuid4().hex,
        action="business:authorization:renew", target_id=row["user_id"], create_user_id=row["user_id"],
        create_user_name="auto-renew", details=dict(status=status, reason=reason,
            business_user_id=str(row["business_user_id"]))))


async def fail(db, row, reason, transient=False):
    count = row["failure_count"] + 1
    retry = transient and count <= 3
    values = dict(status="retry" if retry else "paused", failure_count=count, failure_reason=reason,
        auto_renew=retry, lock_version=row["lock_version"] + 1)
    if retry:
        values["next_renew_time"] = now() + timedelta(minutes=5 * count)
    else:
        values["credential_ciphertext"] = None
    result = await db.execute(credentials.update().where(same_row(row)).values(**values))
    if result.rowcount:
        await record(db, row, values["status"], reason)
    await db.commit()


async def valid_binding(db, scope, locked=False):
    # 只锁当前绑定。员工表仅授予状态查询所需列的 SELECT 权限。
    active = sa.exists().where(employee.c.id == business_scope.c.id, common_filter(employee), employee.c.status == 1)
    stmt = sa.select(business_scope.c.id).where(common_filter(business_scope), active,
        business_scope.c.id == int(scope["user_id"]), business_scope.c.lock_version == scope["version"],
        business_scope.c.business_user_id == int(scope["binding"]["id"]),
        business_scope.c.source_digest == scope["source_digest"])
    return bool(await db.scalar(stmt.with_for_update() if locked else stmt))


def bound_to(row, scope):
    return (row["binding_version"] == scope["version"] and row["source_digest"] == scope["source_digest"]
        and row["business_user_id"] == int(scope["binding"]["id"]))


async def pause_rejected(request, actor, scope, token):
    """只处理被拒绝的原会话，避免并发失败覆盖新授权。"""
    async with login_lock(request, scope):
        try:
            current = await authorized_token(request, actor, scope)
        except AppError:
            return
        if current != token:
            return
        async with request.app.state.storage.session_factory() as db:
            row = await read_row(db, actor.id)
            if row and row["auto_renew"] and bound_to(row, scope):
                await fail(db, row, "业务会话已被拒绝，请重新授权")
        await revoke_session(request, actor, scope)


async def renew(request, actor, scope, *, on_demand=False):
    async with login_lock(request, scope), request.app.state.storage.session_factory() as db:
        row = await read_row(db, actor.id)
        if not row or not row["auto_renew"] or not bound_to(row, scope):
            return
        if not await valid_binding(db, scope) or source_settings(request.app.state.settings)[1] != row["source_digest"]:
            await fail(db, row, "账号或绑定已变化")
            await revoke_session(request, actor, scope)
            return
        if row["last_used_time"] <= now() - IDLE:
            await fail(db, row, "超过七天未使用，请重新授权")
            return
        if row["next_renew_time"] > now() and (not on_demand or row["status"] == "retry"):
            return
        await db.rollback()
        state = await session_status(request, actor, scope)
        if on_demand and state["status"] == "authorized":
            return
        old = None
        try:
            if state["status"] == "authorized":
                old = await authorized_token(request, actor, scope)
                await check_identity(request, old, scope)
            password = unseal(request, scope, row["credential_ciphertext"])
            token, lifetime = await authenticate(request, scope, password)
        except AppError as error:
            transient = error.code in {"business_api_unavailable", "wms_database_unavailable"}
            await fail(db, row, "业务系统暂不可用" if transient else "授权验证失败，请手动重新授权", transient)
            if not transient:
                await revoke_session(request, actor, scope)
            return
        if not await valid_binding(db, scope, locked=True):
            await fail(db, row, "账号或绑定已变化")
            return
        result = await db.execute(credentials.update().where(same_row(row), credentials.c.auto_renew.is_(True)).values(
            status="active", last_renew_time=now(), next_renew_time=schedule(lifetime),
            expires_at=now() + timedelta(seconds=lifetime), failure_count=0, failure_reason="",
            lock_version=row["lock_version"] + 1))
        if not result.rowcount:
            return
        await record(db, row, "active")
        await save_session(request, actor, scope, token, lifetime)
        if old and old != token:
            redis = session_storage(request)
            selected = await redis.get(selection_key(request, actor, scope, old))
            if selected:
                await redis.set(selection_key(request, actor, scope, token), selected, ex=lifetime)
        await db.commit()


async def tool_token(request, actor, scope):
    """仅在实际业务调用时更新活跃时间。不会重放已经发出的业务请求。"""
    try:
        token = await authorized_token(request, actor, scope)
    except AppError as error:
        if error.code != "business_authorization_required":
            raise
        await renew(request, actor, scope, on_demand=True)
        token = await authorized_token(request, actor, scope)
    async with request.app.state.storage.session_factory() as db:
        await db.execute(credentials.update().where(credentials.c.user_id == int(actor.id),
            credentials.c.binding_version == scope["version"], credentials.c.auto_renew.is_(True),
            credentials.c.last_used_time < now() - timedelta(minutes=1)).values(last_used_time=now()))
        await db.commit()
    return token


async def run_due(request, retries_only=False):
    async with request.app.state.storage.session_factory() as db:
        stmt = sa.select(credentials.c.user_id, credentials.c.business_user_id, credentials.c.binding_version,
            credentials.c.source_digest).where(credentials.c.auto_renew.is_(True),
            sa.or_(credentials.c.next_renew_time <= now(), credentials.c.last_used_time <= now() - IDLE))
        if retries_only:
            stmt = stmt.where(credentials.c.status == "retry")
        rows = (await db.execute(stmt.order_by(credentials.c.next_renew_time))).mappings().all()
    for row in rows:
        actor = SimpleNamespace(id=str(row["user_id"]))
        scope = dict(user_id=actor.id, binding=dict(id=str(row["business_user_id"])),
            version=row["binding_version"], source_digest=row["source_digest"], source_changed=False)
        try:
            async with asyncio.timeout(100):
                await renew(request, actor, scope)
        except Exception as exc:
            logger.warning("业务续期未完成 %s", type(exc).__name__)


async def scheduler(app):
    request = SimpleNamespace(app=app)
    tick = 0
    while True:
        try:
            await run_due(request, retries_only=tick != 0)
        except Exception as exc:
            logger.warning("业务续期扫描失败 %s", type(exc).__name__)
        tick = (tick + 1) % 3
        await asyncio.sleep(300)
