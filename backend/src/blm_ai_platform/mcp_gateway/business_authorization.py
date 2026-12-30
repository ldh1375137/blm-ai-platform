"""复用AMS测试环境已有密码登录，仅管理当前中台用户的业务授权"""

import base64
import re
import time

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from blm_ai_platform.mcp_gateway.business import effective_scope
from blm_ai_platform.shared.business_contracts import ApiSite
from blm_ai_platform.shared.business_http import api_request
from blm_ai_platform.mcp_gateway.business_sessions import (
    authorized_token, revoke_session, save_session, session_cipher, session_keys, session_status, session_storage,
)
from blm_ai_platform.mcp_gateway.routes import Actor, Database, audit_action
from blm_ai_platform.mcp_gateway.wms_database import account_summaries
from blm_ai_platform.shared.browser_auth import session_cookie_name
from blm_ai_platform.shared.errors import AppError

router = APIRouter(prefix="/internal/v1/mcp/business/authorization", tags=["business-authorization"])
site = ApiSite(origin="https://ams-test.uparcel.cn", system="AMS")


class AuthorizationLogin(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    password: SecretStr = Field(min_length=2, max_length=50)


async def bound_scope(request, actor, db):
    scope = await effective_scope(db, request.app.state.settings, actor, resolve=False)
    if not scope["binding"] or scope["source_changed"]:
        raise AppError(403, "business_binding_required", "请先联系管理员绑定有效业务账号")
    return scope


async def check_identity(request, token, scope):
    data = await api_request(request.app.state.mcp_http, request.app.state.settings, site, token, "/wms/user/getInfo")
    user = data.get("user") if isinstance(data, dict) else None
    if (not isinstance(user, dict) or str(user.get("id")) != scope["binding"]["id"]
        or str(user.get("status")) != "0" or user.get("hasProxyOwnerLogin") is True):
        raise AppError(403, "business_authorization_identity_mismatch", "登录账号与绑定账号不一致或已不可用，未保存授权")


@router.get("", summary="本人业务授权状态，仅返回绑定账号摘要和本地授权期限")
async def status(actor: Actor, db: Database, request: Request):
    scope = await effective_scope(db, request.app.state.settings, actor, resolve=False)
    account = None
    if scope["binding"] and not scope["source_changed"]:
        accounts = await account_summaries(request.app.state.settings, {int(scope["binding"]["id"])}, scope["source_digest"])
        found = accounts.get(scope["binding"]["id"])
        if found and found["active"]:
            account = {key: found[key] for key in ("id", "username", "display_name")}
    if account is None:
        return dict(status="unbound", account=None, expires_at=None, ready=False)
    ready = request.app.state.settings.business_token_master_key is not None and request.app.state.storage.redis is not None
    state = await session_status(request, actor, scope) if ready else dict(status="unauthorized", expires_at=None)
    if state["status"] == "authorized":
        try:
            await check_identity(request, await authorized_token(request, actor, scope), scope)
        except AppError as error:
            if error.status_code != 403:
                raise
            await session_storage(request).delete(session_keys(request, actor, scope)[0])
            state["status"] = "expired"
    return dict(**state, account=account, ready=ready)


@router.post("/login", summary="以本人绑定账号密码登录AMS，核对身份后加密保存Token，不保存密码")
async def login(body: AuthorizationLogin, actor: Actor, db: Database, request: Request):
    scope = await bound_scope(request, actor, db)
    session_cipher(request)
    accounts = await account_summaries(request.app.state.settings, {int(scope["binding"]["id"])}, scope["source_digest"])
    account = accounts.get(scope["binding"]["id"])
    if not account or not account["active"]:
        raise AppError(403, "business_binding_required", "绑定业务账号已不可用，请联系管理员核对")
    # 沿用业务前端公开的密码传输编码，与AMS现有PasswordUtils保持互通
    padder = padding.PKCS7(128).padder()
    padded = padder.update(body.password.get_secret_value().encode("utf-8")) + padder.finalize()
    encryptor = Cipher(algorithms.AES(b"GQGYl8Xx8mefGx9pQkmdfV76Row7jIYu"), modes.ECB()).encryptor()
    encoded_password = base64.b64encode(encryptor.update(padded) + encryptor.finalize()).decode("ascii")
    if len(encoded_password) > 50:
        raise AppError(422, "business_password_too_long", "密码长度超出业务登录接口支持范围")
    data = await api_request(request.app.state.mcp_http, request.app.state.settings, site, None,
        "/wms/user/login", method="POST", parameters=dict(username=account["username"],
            password=encoded_password, device="API"), user_agent=request.headers.get("user-agent", ""),
        rejection_message="业务登录失败，请核对密码；如账号触发图形验证码，请先在业务系统完成验证后重试")
    expires = data.get("expireIn") if isinstance(data, dict) else None
    if isinstance(expires, str) and re.fullmatch(r"-?[0-9]{1,12}", expires):
        expires = int(expires)
    if (not isinstance(data, dict) or not isinstance(data.get("accessToken"), str)
        or not re.fullmatch(r"[\x21-\x7e]{1,8192}", data["accessToken"])
        or str(data.get("tokenPrefix", "")).strip().lower() != "bearer" or type(expires) is not int):
        raise AppError(502, "business_authorization_response_invalid", "业务登录接口返回格式异常，未保存授权")
    token = SecretStr("Bearer " + data["accessToken"])
    lifetime = min(expires, 28800) if expires != -1 else 28800
    if lifetime <= 0:
        raise AppError(403, "business_authorization_expired", "业务登录Token已失效，请重新授权")
    await check_identity(request, token, scope)
    cookie = SecretStr(request.cookies.get(session_cookie_name(request.app.state.settings.environment), ""))
    current_actor = await request.app.state.internal_client.get_mcp_principal(cookie)
    current_scope = await bound_scope(request, current_actor, db)
    if current_actor.id != actor.id or current_scope != scope:
        raise AppError(409, "business_authorization_changed", "登录会话或业务绑定已变化，请重新授权")
    await audit_action(db, request, actor, "business:authorization:grant", int(actor.id), dict(business_user_id=scope["binding"]["id"]))
    await db.commit()
    await save_session(request, actor, scope, token, lifetime)
    return dict(status="authorized", expires_at=int(time.time()) + lifetime)


@router.post("/revoke", summary="解除本人在AI中台保存的业务授权，不退出业务网页会话")
async def revoke(actor: Actor, db: Database, request: Request):
    scope = await effective_scope(db, request.app.state.settings, actor, resolve=False)
    await revoke_session(request, actor, scope)
    await audit_action(db, request, actor, "business:authorization:revoke", int(actor.id), {})
    await db.commit()
    return dict(status="unauthorized")
