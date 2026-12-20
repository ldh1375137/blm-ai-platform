"""使用成熟 JWT 库验证短期服务身份，不承载员工授权"""

from time import time
from typing import Annotated, Literal
from uuid import uuid4

import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, ValidationError

from blm_ai_platform.shared.context import adopt_internal_context
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.settings import ServiceName, ServiceSettings


class ServiceClaims(BaseModel):
    """服务凭证必须包含受众、有效期和调用范围"""

    model_config = ConfigDict(strict=True, hide_input_in_errors=True)

    iss: ServiceName
    aud: ServiceName
    iat: int
    nbf: int
    exp: int
    jti: str
    token_kind: Literal["blm-service"]
    scope: list[str]


def issue_service_token(settings: ServiceSettings, audience: ServiceName, scopes: frozenset[str]) -> str:
    """按调用方向使用独立凭据，签发固定算法的短期令牌"""
    target = settings.internal_targets.get(audience)
    if target is None:
        raise AppError(503, "internal_target_unconfigured", "内部服务尚未配置")
    if not scopes <= target.scopes:
        raise AppError(403, "service_scope_denied", "服务调用范围不足")
    now = int(time())
    claims = ServiceClaims(
        iss=settings.service_name, aud=audience, iat=now, nbf=now,
        exp=now + settings.internal_token_ttl_seconds, jti=uuid4().hex,
        token_kind="blm-service", scope=sorted(scopes),
    )
    return jwt.encode(claims.model_dump(), target.secret.get_secret_value(), algorithm="HS256")


async def authenticate_service(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))],
) -> ServiceClaims:
    """未验证的 issuer 只用于查找配置，校验通过后才建立可信上下文"""
    if credentials is None:
        raise AppError(401, "invalid_service_token", "内部服务认证失败")
    settings: ServiceSettings = request.app.state.settings
    try:
        unverified = jwt.decode(credentials.credentials, options={"verify_signature": False})
        issuer = unverified.get("iss")
        if not isinstance(issuer, str) or issuer not in settings.trusted_callers:
            raise jwt.InvalidTokenError()
        caller = settings.trusted_callers[issuer]
        payload = jwt.decode(
            credentials.credentials, caller.secret.get_secret_value(), algorithms=["HS256"],
            audience=settings.service_name, issuer=issuer,
            options={"require": list(ServiceClaims.model_fields), "strict_aud": True},
        )
        claims = ServiceClaims.model_validate(payload)
        if not claims.jti or not 0 < claims.exp - claims.iat <= 300 or claims.nbf != claims.iat:
            raise jwt.InvalidTokenError()
    except (jwt.InvalidTokenError, ValidationError):
        raise AppError(401, "invalid_service_token", "内部服务认证失败") from None
    if not frozenset(claims.scope) <= caller.scopes:
        raise AppError(403, "service_scope_denied", "服务调用范围不足")
    adopt_internal_context(request)
    return claims


def require_service_scope(scope: str):
    """接口显式要求调用范围，服务身份本身不代表业务权限"""

    async def require_scope(claims: Annotated[ServiceClaims, Depends(authenticate_service)]) -> ServiceClaims:
        if scope not in claims.scope:
            raise AppError(403, "service_scope_denied", "服务调用范围不足")
        return claims

    return require_scope
