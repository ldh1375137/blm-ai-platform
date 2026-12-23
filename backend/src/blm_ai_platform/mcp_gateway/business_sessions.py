"""业务授权Token仅在服务端加密保存，绑定版本变化即无法继续使用旧授权"""

import json
import time

from pydantic import SecretStr
from cryptography.fernet import InvalidToken

from blm_ai_platform.platform_gateway.credentials import credential_cipher
from blm_ai_platform.shared.errors import AppError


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
