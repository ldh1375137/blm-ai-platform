"""飞书设备授权扫码登录，设备码只保存在服务端并绑定发起浏览器"""

import hashlib
import json
import secrets
import time
from typing import Literal
from urllib.parse import urlsplit

import httpx
import sqlalchemy as sa
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.exc import IntegrityError
from starlette.responses import JSONResponse

from blm_ai_platform.auth_service.feishu import LoginStart, configured, profile_from_token, synchronize_employee
from blm_ai_platform.auth_service.models import feishu_identity
from blm_ai_platform.auth_service.routes import Database, SessionStore, current_account, establish_session, limit_login, session_key
from blm_ai_platform.auth_service.system_catalog import ROUTES
from blm_ai_platform.shared.browser_auth import protect_browser_request
from blm_ai_platform.shared.errors import AppError


router = APIRouter(prefix="/api/v1/auth/feishu/qr", tags=["feishu-auth"],
                   dependencies=[Depends(protect_browser_request)])


class QrChallenge(BaseModel):
    """随机挑战标识不包含设备码，还须结合HttpOnly浏览器Cookie使用"""

    model_config = ConfigDict(extra="forbid")
    challenge_id: str = Field(min_length=32, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")


class QrStart(LoginStart):
    purpose: Literal["login", "key_reveal"] = "login"


def browser_cookie(request):
    return "__Host-blm_feishu_qr" if request.app.state.settings.environment == "production" else "blm_feishu_qr"


def challenge_key(request, challenge_id):
    browser = request.cookies.get(browser_cookie(request), "")
    if not browser or len(browser) > 100:
        raise AppError(400, "feishu_qr_expired", "二维码已失效，请刷新后重新扫码")
    digest = hashlib.sha256((browser + ":" + challenge_id).encode()).hexdigest()
    return request.app.state.storage.redis_key("feishu-qr:" + digest)


async def device_request(settings, path, data):
    """使用官方设备授权及令牌端点，不跟随重定向或回显上游响应"""
    try:
        async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
            response = await client.post("https://accounts.feishu.cn" + path, data=data,
                auth=httpx.BasicAuth(settings.feishu_app_id, settings.feishu_app_secret.get_secret_value())
                    if path == "/oauth/v1/device_authorization" else None,
                follow_redirects=False)
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError("invalid_device_response")
        if result.get("error") in {"authorization_pending", "slow_down", "access_denied", "expired_token"}:
            return result
        response.raise_for_status()
        if result.get("error") or result.get("code", 0) != 0:
            raise ValueError("invalid_device_response")
        return result
    except (httpx.HTTPError, ValueError):
        raise AppError(502, "feishu_qr_unavailable", "飞书扫码服务暂不可用，请刷新重试或使用其他登录方式") from None


@router.post("/start", summary="发起绑定当前浏览器的飞书设备授权，不返回设备码或令牌")
async def start(body: QrStart, request: Request, redis: SessionStore, session: Database):
    settings = configured(request)
    if body.return_to not in ROUTES:
        raise AppError(422, "invalid_return_path", "登录返回地址不合法")
    account = await current_account(request, session, redis) if body.purpose == "key_reveal" else None
    await limit_login(request, redis)
    result = await device_request(settings, "/oauth/v1/device_authorization", {"client_id": settings.feishu_app_id})
    url = result.get("verification_uri_complete", "")
    try:
        parsed = urlsplit(url) if isinstance(url, str) else None
        port = parsed.port if parsed else None
    except ValueError:
        parsed, port = None, None
    device_code, user_code = result.get("device_code"), result.get("user_code")
    expires, interval = result.get("expires_in"), result.get("interval", 5)
    if (not parsed or parsed.scheme != "https" or parsed.hostname != "accounts.feishu.cn"
            or parsed.username or parsed.password or port not in (None, 443)
            or not isinstance(device_code, str) or not device_code
            or not isinstance(user_code, str) or not user_code
            or type(expires) is not int or not 1 <= expires <= 3600
            or type(interval) is not int or not 1 <= interval <= 60):
        raise AppError(502, "feishu_qr_unavailable", "飞书二维码信息无效，请重试")
    browser = request.cookies.get(browser_cookie(request)) or secrets.token_urlsafe(32)
    challenge_id = secrets.token_urlsafe(32)
    key = request.app.state.storage.redis_key("feishu-qr:" + hashlib.sha256((browser + ":" + challenge_id).encode()).hexdigest())
    await redis.set(key, json.dumps({"device_code": device_code, "return_to": body.return_to,
        "purpose": body.purpose, "user_id": account.id if account else None,
        "session_key": session_key(request) if account else None,
        "interval": interval, "expires_at": time.time() + expires}), ex=expires)
    response = JSONResponse({"challenge_id": challenge_id, "verification_url": url, "user_code": user_code,
                             "expires_in": expires, "interval": interval}, headers={"Cache-Control": "no-store"})
    response.set_cookie(browser_cookie(request), browser, max_age=expires, httponly=True, samesite="strict", path="/",
                        secure=settings.environment == "production")
    return response


@router.post("/cancel", summary="取消当前浏览器指定的扫码挑战，不影响其他浏览器或已建立会话")
async def cancel(body: QrChallenge, request: Request, redis: SessionStore):
    await redis.delete(challenge_key(request, body.challenge_id))
    return JSONResponse({"status": "cancelled"}, headers={"Cache-Control": "no-store"})


@router.post("/poll", summary="按飞书间隔等待授权，完成登录或同员工Key查看验证")
async def poll(body: QrChallenge, request: Request, session: Database, redis: SessionStore):
    settings = configured(request)
    key = challenge_key(request, body.challenge_id)
    raw = await redis.get(key)
    if not raw:
        raise AppError(400, "feishu_qr_expired", "二维码已失效，请刷新后重新扫码")
    saved = json.loads(raw)
    current = await current_account(request, session, redis) if saved.get("purpose") == "key_reveal" else None
    if current and (current.id != saved["user_id"] or session_key(request) != saved["session_key"]):
        raise AppError(403, "key_reveal_session_changed", "当前登录会话已变化，请重新扫码")
    remaining = int(saved["expires_at"] - time.time())
    if remaining <= 0:
        await redis.delete(key)
        raise AppError(400, "feishu_qr_expired", "二维码已过期，请刷新后重新扫码")
    pending = JSONResponse({"status": "pending", "interval": saved["interval"]}, headers={"Cache-Control": "no-store"})
    if not await redis.set(key + ":pace", "1", nx=True, ex=saved["interval"]):
        return pending
    # 锁覆盖挑战剩余有效期，避免并发兑换一次性设备码及重复建立会话
    if not await redis.set(key + ":lock", "1", nx=True, ex=remaining + 1):
        return pending
    try:
        result = await device_request(settings, "/oauth/v3/token", {
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code", "device_code": saved["device_code"],
            "client_id": settings.feishu_app_id, "client_secret": settings.feishu_app_secret.get_secret_value(),
        })
        error = result.get("error")
        if error == "authorization_pending":
            return pending
        if error == "slow_down":
            saved["interval"] = min(saved["interval"] + 5, 60)
            # 仅更新仍存在的挑战，不复活已取消或过期的二维码
            await redis.set(key, json.dumps(saved), xx=True, keepttl=True)
            await redis.set(key + ":pace", "1", ex=saved["interval"])
            return JSONResponse({"status": "pending", "interval": saved["interval"]}, headers={"Cache-Control": "no-store"})
        if error:
            await redis.delete(key)
            raise AppError(400, "feishu_qr_denied" if error == "access_denied" else "feishu_qr_expired",
                           "飞书授权已拒绝或二维码已过期，请重新发起")
        if not await redis.getdel(key):
            raise AppError(400, "feishu_qr_expired", "扫码请求已取消或失效，请重新发起")
        async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
            identity, profile, departments = await profile_from_token(settings, client, result.get("access_token"))
        if current:
            status = profile.status
            binding = await session.scalar(sa.select(feishu_identity.c.user_id).where(
                feishu_identity.c.app_id == settings.feishu_app_id,
                feishu_identity.c.tenant_key == identity.tenant_key,
                feishu_identity.c.open_id == identity.open_id,
                feishu_identity.c.tenant_id == 0, feishu_identity.c.is_deleted == 0,
                feishu_identity.c.status == 1))
            if (binding != current.id or not status.is_activated or status.is_frozen
                    or status.is_resigned or status.is_exited):
                raise AppError(403, "key_reveal_identity_mismatch", "扫码飞书身份与当前员工不一致，请使用本人飞书账号")
            proof = secrets.token_urlsafe(32)
            proof_key = request.app.state.storage.redis_key(
                "key-reveal-proof:" + hashlib.sha256(proof.encode()).hexdigest())
            await redis.set(proof_key, f"{current.id}:{session_key(request)}", ex=60)
            return JSONResponse({"status": "verified", "proof": proof}, headers={"Cache-Control": "no-store"})
        account = await synchronize_employee(session, settings, identity, profile, departments)
        response = JSONResponse({"status": "complete", "return_to": saved["return_to"]}, headers={"Cache-Control": "no-store"})
        await establish_session(request, response, redis, account)
        return response
    except AppError:
        await session.rollback()
        raise
    except (ValidationError, IntegrityError):
        await session.rollback()
        raise AppError(502, "invalid_feishu_identity", "飞书身份校验失败，请重新扫码或联系管理员") from None
    finally:
        await redis.delete(key + ":lock")
