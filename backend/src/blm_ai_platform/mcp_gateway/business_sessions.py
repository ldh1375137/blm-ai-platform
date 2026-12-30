"""业务授权Token仅在服务端加密保存，绑定版本变化即无法继续使用旧授权"""

import hashlib
import json
import re
import time

from pydantic import SecretStr
from cryptography.fernet import InvalidToken

from blm_ai_platform.platform_gateway.credentials import credential_cipher
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.business_contracts import ApiSite
from blm_ai_platform.shared.business_http import api_request

site = ApiSite(origin="https://ams-test.uparcel.cn", system="AMS")


def session_keys(request, actor, scope):
    storage = request.app.state.storage
    key = storage.redis_key(f"business-authorization:{actor.id}:{scope['version']}:{scope['source_digest']}")
    return key + ":token", key + ":status"


def session_storage(request):
    redis = request.app.state.storage.redis
    if redis is None:
        raise AppError(503, "business_authorization_storage_missing", "业务授权存储尚未配置")
    return redis


def session_cipher(request):
    try:
        return credential_cipher(request.app.state.settings.business_token_master_key)
    except AppError:
        raise AppError(503, "business_authorization_key_missing", "业务授权加密主密钥未配置或格式无效，请联系管理员") from None


async def session_status(request, actor, scope):
    token_key, status_key = session_keys(request, actor, scope)
    redis = session_storage(request)
    token, status = await redis.mget(token_key, status_key)
    if not status:
        return dict(status="unauthorized", expires_at=None)
    state = json.loads(status)
    return dict(status="authorized" if token and state["expires_at"] > time.time() else "expired",
        expires_at=state["expires_at"])


async def save_session(request, actor, scope, token, lifetime):
    token_key, status_key = session_keys(request, actor, scope)
    expires_at = int(time.time()) + lifetime
    encrypted = session_cipher(request).encrypt(token.get_secret_value().encode()).decode()
    async with session_storage(request).pipeline(transaction=True) as pipe:
        pipe.set(token_key, encrypted, ex=lifetime)
        pipe.set(status_key, json.dumps(dict(expires_at=expires_at)), ex=lifetime + 604800)
        await pipe.execute()


async def revoke_session(request, actor, scope):
    await session_storage(request).delete(*session_keys(request, actor, scope))


async def authorized_token(request, actor, scope):
    if not scope["binding"] or scope["source_changed"]:
        raise AppError(403, "business_binding_required", "请先联系管理员核对业务账号绑定")
    state = await session_status(request, actor, scope)
    if state["status"] != "authorized":
        raise AppError(403, "business_authorization_required", "业务系统尚未授权或授权已过期，请前往个人资料 → 业务系统授权")
    ciphertext = await session_storage(request).get(session_keys(request, actor, scope)[0])
    if not ciphertext:
        raise AppError(403, "business_authorization_required", "业务授权已过期，请前往个人资料重新授权")
    try:
        return SecretStr(session_cipher(request).decrypt(ciphertext.encode()).decode())
    except (InvalidToken, ValueError, UnicodeError):
        raise AppError(503, "business_authorization_decryption_failed", "业务授权无法解密，请重新授权或联系管理员") from None


def selection_key(request, actor, scope, token):
    fingerprint = hashlib.sha256(token.get_secret_value().encode()).hexdigest()
    return session_keys(request, actor, scope)[1] + ":proxy-owner:" + fingerprint


def check_owner(scope, owner_id):
    if (scope.get("binding_error") or not isinstance(owner_id, str) or not owner_id.isascii()
            or not owner_id.isdecimal() or owner_id.startswith("0") or len(owner_id) > 19 or int(owner_id) >= 2**63
            or not (scope.get("business_admin") or owner_id in scope.get("proxy_owners", []))):
        raise AppError(403, "oms_owner_denied", "货主不在本人 AMS 直接授权范围内，请核对业务权限")
    return owner_id


async def check_identity(request, token, scope):
    data = await api_request(request.app.state.mcp_http, request.app.state.settings, site, token, "/wms/user/getInfo")
    user = data.get("user") if isinstance(data, dict) else None
    if (not isinstance(user, dict) or str(user.get("id")) != scope["binding"]["id"]
            or str(user.get("status")) != "0" or user.get("hasProxyOwnerLogin") is True):
        raise AppError(403, "business_authorization_identity_mismatch", "请使用已绑定的有效 AMS 员工账号重新授权")
    permissions = data.get("permissions")
    return isinstance(permissions, list) and any(p in ("system:owner:proxy", "*:*:*", "*") for p in permissions)


async def proxy_token(request, actor, scope, token, owner_id):
    # 每次使用员工会话向 AMS 申请当前货主身份，不落库、不跨请求复用。
    if scope.get("binding_error") or not (scope.get("business_admin") or scope.get("proxy_owners")):
        raise AppError(403, "oms_owner_denied", "当前员工没有可代登录的直接关联货主，请核对 AMS 权限")
    if not owner_id:
        owner_id = await session_storage(request).get(selection_key(request, actor, scope, token))
        owners = scope.get("proxy_owners", [])
        if not owner_id and len(owners) == 1 and not scope.get("business_admin"):
            owner_id = owners[0]
        if not owner_id:
            raise AppError(409, "oms_selection_required", "请在个人资料的业务系统授权中选择 OMS 货主")
    check_owner(scope, owner_id)
    await check_identity(request, token, scope)
    data = await api_request(request.app.state.mcp_http, request.app.state.settings, site, token,
        "/wms/user/proxyOwnerLogin", parameters={"ownerId": owner_id},
        rejection_message="AMS 未允许代登录，请核对货主状态、代登录权限和货主范围")
    if (not isinstance(data, dict) or str(data.get("ownerId")) != owner_id
            or str(data.get("tokenPrefix", "")).strip().lower() != "bearer"
            or not re.fullmatch(r"[1-9][0-9]{0,11}", str(data.get("expireIn")))
            or not isinstance(data.get("accessToken"), str)
            or not re.fullmatch(r"[!-~]{1,8192}", data["accessToken"])):
        raise AppError(403, "oms_proxy_invalid", "AMS 返回的货主授权无效")
    return owner_id, SecretStr("Bearer " + data["accessToken"])
