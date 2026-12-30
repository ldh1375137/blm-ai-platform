"""复用AMS测试环境已有密码登录，仅管理当前中台用户的业务授权"""

import time
from contextlib import nullcontext

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from blm_ai_platform.mcp_gateway.business import effective_scope
from blm_ai_platform.shared.authorization import capable, environment_id, resource_allowed
from blm_ai_platform.mcp_gateway import business_renewal as renewal
from blm_ai_platform.mcp_gateway.business_sessions import (
    check_identity, check_owner, selection_key,
    authorized_token, revoke_session, save_session, session_cipher, session_status, session_storage,
)
from blm_ai_platform.mcp_gateway.routes import Actor, Database, audit_action
from blm_ai_platform.mcp_gateway.wms_database import account_summaries, owner_options
from blm_ai_platform.shared.browser_auth import session_cookie_name
from blm_ai_platform.shared.errors import AppError

router = APIRouter(prefix="/internal/v1/mcp/business/authorization", tags=["business-authorization"])


class AuthorizationLogin(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    auto_renew: bool = False
    password: SecretStr = Field(min_length=2, max_length=50)


async def bound_scope(request, actor, db):
    scope = await effective_scope(db, request.app.state.settings, actor, resolve=False)
    if not scope["binding"] or scope["source_changed"]:
        raise AppError(403, "business_binding_required", "请先联系管理员绑定有效业务账号")
    return scope


class OwnerSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    owner_id: str | None = Field(pattern=r"^[1-9][0-9]{0,18}$")


def oms_access(actor, settings):
    return capable(actor, "credential:use") and resource_allowed(
        actor, "connector", 3, "use_credential", environment_id(settings))


@router.post("/select", summary="选择本人 OMS 默认货主，空值清除选择")
async def select_owner(body: OwnerSelection, actor: Actor, db: Database, request: Request):
    if not oms_access(actor, request.app.state.settings):
        raise AppError(403, "permission_denied", "没有 OMS 凭据使用权限")
    scope = await effective_scope(db, request.app.state.settings, actor)
    token = await authorized_token(request, actor, scope)
    if body.owner_id:
        check_owner(scope, body.owner_id)
    key = selection_key(request, actor, scope, token)
    await audit_action(db, request, actor, "business:authorization:select", int(actor.id),
        dict(business_user_id=scope["binding"]["id"], owner_id=body.owner_id))
    await db.commit()
    if body.owner_id:
        state = await session_status(request, actor, scope)
        await session_storage(request).set(key, body.owner_id, ex=max(1, int(state["expires_at"] or 0) - int(time.time())))
    else:
        await session_storage(request).delete(key)
    return dict(status="selected")


@router.get("", summary="本人统一业务授权状态、资源范围和默认货主")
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
    resources = {}
    if state["status"] == "authorized":
        token = None
        try:
            token = await authorized_token(request, actor, scope)
            proxy_permission = await check_identity(request, token, scope)
        except AppError as error:
            if error.status_code != 403:
                raise
            if token:
                await renewal.pause_rejected(request, actor, scope, token)
            state["status"] = "expired"
        else:
            resolved = await effective_scope(db, request.app.state.settings, actor)
            if resolved["version"] != scope["version"] or resolved["source_changed"]:
                raise AppError(409, "business_scope_changed", "绑定已变化，请刷新授权状态")
            if not resolved["binding_error"]:
                allowed = oms_access(actor, request.app.state.settings)
                selected = await session_storage(request).get(selection_key(request, actor, scope, token))
                owner_ids = list(resolved["proxy_owners"]) if allowed else []
                if allowed and resolved["business_admin"] and selected and selected not in owner_ids:
                    owner_ids.append(selected)
                options = await owner_options(request.app.state.settings, scope["binding"], scope["source_digest"], owner_ids)
                resources = dict(owners=None if resolved["owners_all"] else len(resolved["owners"]),
                    warehouses=None if resolved["warehouses_all"] else len(resolved["warehouses"]),
                    oms_access=allowed, proxy_permission=proxy_permission, admin=resolved["business_admin"],
                    owner_ids=resolved["proxy_owners"] if allowed else [], owner_options=options,
                    selected=selected if allowed else None)
    return dict(**state, account=account, ready=ready, resources=resources or None,
        renewal=await renewal.renewal_info(db, request, actor))


@router.post("/login", summary="本人授权 AMS，明确同意后加密托管登录凭据")
async def login(body: AuthorizationLogin, actor: Actor, db: Database, request: Request):
    scope = await bound_scope(request, actor, db)
    session_cipher(request)
    if body.auto_renew:
        renewal.password_cipher(request)
    async with renewal.login_lock(request, scope):
        token, lifetime = await renewal.authenticate(request, scope, body.password, request.headers.get("user-agent", ""))
        cookie = SecretStr(request.cookies.get(session_cookie_name(request.app.state.settings.environment), ""))
        current_actor = await request.app.state.internal_client.get_mcp_principal(cookie)
        if current_actor.id != actor.id or not await renewal.valid_binding(db, scope, locked=True):
            raise AppError(409, "business_authorization_changed", "登录会话或业务绑定已变化，请重新授权")
        await renewal.store_consent(db, request, actor, scope, body.password if body.auto_renew else None, lifetime)
        await audit_action(db, request, actor, "business:authorization:grant", int(actor.id),
            dict(business_user_id=scope["binding"]["id"], auto_renew=body.auto_renew))
        await save_session(request, actor, scope, token, lifetime)
        await db.commit()
    return dict(status="authorized", expires_at=int(time.time()) + lifetime)


@router.post("/disable-renewal", summary="关闭自动续期并清除托管密码，保留当前会话")
async def disable_renewal(actor: Actor, db: Database, request: Request):
    scope = await effective_scope(db, request.app.state.settings, actor, resolve=False)
    async with renewal.login_lock(request, scope) if scope["binding"] else nullcontext():
        await renewal.clear(db, actor.id)
        await audit_action(db, request, actor, "business:authorization:disable-renewal", int(actor.id), {})
        await db.commit()
    return dict(status="off")


@router.post("/revoke", summary="删除托管凭据和中台业务授权，不退出业务网页会话")
async def revoke(actor: Actor, db: Database, request: Request):
    scope = await effective_scope(db, request.app.state.settings, actor, resolve=False)
    async with renewal.login_lock(request, scope) if scope["binding"] else nullcontext():
        await renewal.clear(db, actor.id)
        await audit_action(db, request, actor, "business:authorization:revoke", int(actor.id), {})
        await revoke_session(request, actor, scope)
        await db.commit()
    return dict(status="unauthorized")
