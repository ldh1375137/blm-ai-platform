"""国内飞书授权码登录，按企业和应用内员工标识建立中台身份"""

import base64
import hashlib
import json
import re
import secrets
from urllib.parse import urlencode, urlsplit

import httpx
import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.exc import IntegrityError
from starlette.responses import JSONResponse, RedirectResponse

from blm_ai_platform.auth_service.models import (
    auth_department, auth_role, auth_user_role, feishu_department, feishu_identity, platform_user,
)
from blm_ai_platform.auth_service.department_membership import synchronize_departments
from blm_ai_platform.auth_service.permissions import audit_change
from blm_ai_platform.auth_service.routes import (
    Database, SessionStore, establish_session, limit_login, load_account,
)
from blm_ai_platform.auth_service.system_catalog import ROUTES
from blm_ai_platform.shared.browser_auth import protect_browser_request
from blm_ai_platform.shared.errors import AppError


router = APIRouter(prefix="/api/v1/auth/feishu", tags=["feishu-auth"],
                   dependencies=[Depends(protect_browser_request)])


class LoginStart(BaseModel):
    """登录成功仅跳回已实现页面，不接受外部地址"""

    model_config = ConfigDict(extra="forbid")
    return_to: str = "/"


class FeishuUser(BaseModel):
    """只接收认证所需字段，不读取手机号、邮箱等个人联系方式"""

    open_id: str = Field(min_length=1, max_length=80, pattern=r"^ou_[A-Za-z0-9_-]+$")
    tenant_key: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=100)


class EmployeeStatus(BaseModel):
    """飞书通讯录中的在职与冻结状态，缺少状态时拒绝登录"""

    model_config = ConfigDict(strict=True)
    is_activated: bool
    is_frozen: bool
    is_resigned: bool
    is_exited: bool


class EmployeeProfile(BaseModel):
    """登录时读取的员工及部门快照"""

    open_id: str = Field(min_length=1, max_length=80, pattern=r"^ou_[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=100)
    department_ids: list[str] = Field(max_length=100)
    status: EmployeeStatus


def configured(request: Request):
    settings = request.app.state.settings
    callback = urlsplit(settings.feishu_redirect_uri)
    if (not settings.feishu_app_id or not settings.feishu_app_secret or not settings.feishu_tenant_key
            or callback.path != "/api/v1/auth/feishu/callback" or callback.query or callback.fragment
            or not callback.hostname or callback.username or callback.password
            or (callback.scheme != "https" and not (settings.environment != "production"
                and callback.scheme == "http" and callback.hostname in {"127.0.0.1", "localhost", "192.168.2.235"}))):
        raise AppError(503, "feishu_not_configured", "飞书登录尚未配置，请联系管理员")
    return settings


def oauth_cookie(request: Request) -> str:
    return "__Host-blm_feishu_state" if request.app.state.settings.environment == "production" else "blm_feishu_state"


async def feishu_request(client: httpx.AsyncClient, method: str, path: str, **kwargs) -> dict:
    """固定访问国内飞书官方接口，不回显第三方响应或自动跟随重定向"""
    try:
        response = await client.request(method, "https://open.feishu.cn/open-apis/" + path,
                                        follow_redirects=False, **kwargs)
        data = response.json()
        if isinstance(data, dict) and data.get("code") == 99991672:
            raise AppError(502, "feishu_permission_denied", "飞书应用缺少通讯录读取权限，请管理员开通权限并发布生效")
        response.raise_for_status()
        if not isinstance(data, dict) or data.get("code", 0) != 0 or data.get("error"):
            raise ValueError("invalid_feishu_response")
        return data
    except (httpx.HTTPError, ValueError):
        raise AppError(502, "feishu_unavailable", "飞书认证或通讯录读取失败，请检查权限、可用范围和应用配置") from None


async def login_profile(settings, code: str, verifier: str):
    async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
        token = await feishu_request(client, "POST", "authen/v2/oauth/token", json={
            "grant_type": "authorization_code", "client_id": settings.feishu_app_id,
            "client_secret": settings.feishu_app_secret.get_secret_value(), "code": code,
            "redirect_uri": settings.feishu_redirect_uri, "code_verifier": verifier,
        })
        return await profile_from_token(settings, client, token.get("access_token"))


async def profile_from_token(settings, client, access_token):
    """两种飞书授权方式共用企业、员工在职与部门校验"""
    if not isinstance(access_token, str) or not access_token:
        raise AppError(502, "invalid_feishu_identity", "飞书未返回有效登录凭据")
    info = await feishu_request(client, "GET", "authen/v1/user_info",
                                headers={"Authorization": "Bearer " + access_token})
    identity = FeishuUser.model_validate(info.get("data"))
    if identity.tenant_key != settings.feishu_tenant_key:
        raise AppError(403, "feishu_tenant_mismatch", "请使用指定企业的飞书员工身份登录")
    tenant = await feishu_request(client, "POST", "auth/v3/tenant_access_token/internal", json={
        "app_id": settings.feishu_app_id, "app_secret": settings.feishu_app_secret.get_secret_value(),
    })
    tenant_token = tenant.get("tenant_access_token")
    if not isinstance(tenant_token, str) or not tenant_token:
        raise AppError(502, "invalid_feishu_identity", "飞书未返回有效应用凭据")
    headers = {"Authorization": "Bearer " + tenant_token}
    employee = await feishu_request(client, "GET", "contact/v3/users/" + identity.open_id,
                                    headers=headers, params={"user_id_type": "open_id", "department_id_type": "open_department_id"})
    profile = EmployeeProfile.model_validate(employee.get("data", {}).get("user"))
    if profile.open_id != identity.open_id:
        raise AppError(502, "invalid_feishu_identity", "飞书员工身份不一致")
    status = profile.status
    if not status.is_activated or status.is_frozen or status.is_resigned or status.is_exited:
        return identity, profile, []
    departments = []
    for department_id in dict.fromkeys(profile.department_ids):
        if department_id == "0":
            continue
        if not re.fullmatch(r"od-[A-Za-z0-9_-]+", department_id) or len(department_id) > 80:
            raise AppError(502, "invalid_feishu_department", "飞书部门标识不合法")
        item = await feishu_request(client, "GET", "contact/v3/departments/" + department_id,
            headers=headers, params={"department_id_type": "open_department_id"})
        department = item.get("data", {}).get("department", {})
        name = department.get("name")
        if (department.get("open_department_id") != department_id or not isinstance(name, str)
                or not name.strip() or len(name) > 100 or department.get("status", {}).get("is_deleted") is not False):
            raise AppError(502, "invalid_feishu_department", "飞书部门不存在或信息不完整")
        departments.append((department_id, name))
    return identity, profile, departments


async def synchronize_employee(session, settings, identity, profile, departments):
    """登录事务内同步飞书目录，角色仍由中台维护，不按姓名或邮箱合并旧员工"""
    # 统一锁顺序与角色管理一致，避免并发首次登录重复建人与权限变更交错
    await session.execute(sa.select(auth_role.c.id).where(auth_role.c.id == 4).with_for_update())
    binding = (await session.execute(sa.select(feishu_identity).where(
        feishu_identity.c.app_id == settings.feishu_app_id, feishu_identity.c.tenant_key == identity.tenant_key,
        feishu_identity.c.open_id == identity.open_id, feishu_identity.c.tenant_id == 0,
    ).with_for_update())).mappings().one_or_none()
    status = profile.status
    if not status.is_activated or status.is_frozen or status.is_resigned or status.is_exited:
        if binding:
            await session.execute(platform_user.update().where(platform_user.c.id == binding["user_id"]).values(
                status=0 if status.is_frozen or status.is_resigned or status.is_exited else 2,
                session_version=platform_user.c.session_version + 1,
                lock_version=platform_user.c.lock_version + 1, modify_date=sa.func.utc_timestamp()))
            await session.commit()
        raise AppError(403, "feishu_employee_unavailable", "飞书员工未激活、已冻结或已离职")
    if binding and (binding["is_deleted"] or binding["status"] != 1):
        raise AppError(403, "feishu_identity_disabled", "该飞书身份关联已停用")
    department_ids = []
    for external_id, name in departments:
        mapped = await session.scalar(sa.select(feishu_department.c.department_id).where(
            feishu_department.c.tenant_key == identity.tenant_key,
            feishu_department.c.open_department_id == external_id, feishu_department.c.is_deleted == 0,
        ))
        if mapped is None:
            mapped = secrets.randbelow(2**63 - 1) + 1
            await session.execute(auth_department.insert().values(id=mapped, name=name, status=1))
            await session.execute(feishu_department.insert().values(id=secrets.randbelow(2**63 - 1) + 1,
                department_id=mapped, tenant_key=identity.tenant_key, open_department_id=external_id))
        else:
            await session.execute(auth_department.update().where(auth_department.c.id == mapped).values(
                name=name, status=1, lock_version=auth_department.c.lock_version + 1, modify_date=sa.func.utc_timestamp()))
        department_ids.append(mapped)
    # 现有预算及数据范围使用单部门，采用飞书返回的第一个有效部门，不叠加跨部门权限
    department_id = department_ids[0] if department_ids else 0
    created = binding is None
    if created:
        user_id = secrets.randbelow(2**63 - 1) + 1
        bootstrap_admin = identity.open_id == settings.feishu_bootstrap_admin_open_id
        await session.execute(platform_user.insert().values(id=user_id, username="fs_" + str(user_id),
            display_name=profile.name, status=1, department_id=department_id, admin=int(bootstrap_admin)))
        await session.execute(feishu_identity.insert().values(id=secrets.randbelow(2**63 - 1) + 1,
            user_id=user_id, app_id=settings.feishu_app_id, tenant_key=identity.tenant_key, open_id=identity.open_id))
        for role_id in ([1, 4] if bootstrap_admin else [1]):
            await session.execute(auth_user_role.insert().values(id=secrets.randbelow(2**63 - 1) + 1,
                user_id=user_id, role_id=role_id))
    else:
        user_id = binding["user_id"]
        row = (await session.execute(sa.select(platform_user).where(platform_user.c.id == user_id,
            platform_user.c.is_deleted == 0, platform_user.c.tenant_id == 0).with_for_update())).mappings().one_or_none()
        if row is None:
            raise AppError(403, "feishu_identity_disabled", "关联员工已删除")
        if row["status"] == 2:
            raise AppError(403, "feishu_employee_pending_sync", "该员工尚未启用，请激活飞书后由管理员重新同步组织架构")
        if row["display_name"] != profile.name or row["department_id"] != department_id or row["status"] != 1:
            values = dict(display_name=profile.name, department_id=department_id, status=1,
                          lock_version=platform_user.c.lock_version + 1, modify_date=sa.func.utc_timestamp())
            if row["department_id"] != department_id or row["status"] != 1:
                values["session_version"] = platform_user.c.session_version + 1
            await session.execute(platform_user.update().where(platform_user.c.id == user_id).values(**values))
    await synchronize_departments(session, user_id, department_ids)
    account = await load_account(session, platform_user.c.id == user_id, settings=settings)
    await audit_change(session, account, "feishu:provision" if created else "feishu:login", user_id,
                       {"department_id": str(department_id), "role_ids": account.role_ids})
    await session.commit()
    return account


@router.post("/authorize", summary="同源发起飞书授权，状态仅在当前浏览器和五分钟内有效")
async def authorize(body: LoginStart, request: Request, redis: SessionStore):
    settings = configured(request)
    if body.return_to not in ROUTES:
        raise AppError(422, "invalid_return_path", "登录返回地址不合法")
    await limit_login(request, redis)
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    key = request.app.state.storage.redis_key("feishu-state:" + hashlib.sha256(state.encode()).hexdigest())
    await redis.set(key, json.dumps({"verifier": verifier, "return_to": body.return_to}), ex=300)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    parameters = {"client_id": settings.feishu_app_id, "response_type": "code",
        "redirect_uri": settings.feishu_redirect_uri, "state": state,
        "target_tenant": settings.feishu_tenant_key, "code_challenge": challenge, "code_challenge_method": "S256"}
    response = JSONResponse({"url": "https://accounts.feishu.cn/open-apis/authen/v1/authorize?" + urlencode(parameters)},
                            headers={"Cache-Control": "no-store"})
    response.set_cookie(oauth_cookie(request), state, max_age=300, httponly=True, samesite="lax", path="/",
                        secure=settings.environment == "production")
    return response


@router.get("/callback", summary="校验一次性浏览器状态并交换飞书身份，不向前端返回第三方令牌")
async def callback(request: Request, session: Database, redis: SessionStore,
                   state: str = Query(default="", max_length=100), code: str = Query(default="", max_length=4096),
                   error: str = Query(default="", max_length=300)):
    response = RedirectResponse("/login?feishu_error=login_failed", status_code=303,
                                headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
    response.delete_cookie(oauth_cookie(request), path="/", httponly=True, samesite="lax",
                           secure=request.app.state.settings.environment == "production")
    try:
        settings = configured(request)
        browser_state = request.cookies.get(oauth_cookie(request), "")
        if not state or not browser_state or not secrets.compare_digest(state, browser_state):
            raise AppError(400, "invalid_oauth_state", "登录状态无效，请重新发起")
        key = request.app.state.storage.redis_key("feishu-state:" + hashlib.sha256(state.encode()).hexdigest())
        saved = await redis.getdel(key)
        if not saved or error or not code:
            raise AppError(400, "invalid_oauth_callback", "授权已取消或登录状态已过期")
        saved = json.loads(saved)
        identity, profile, departments = await login_profile(settings, code, saved["verifier"])
        account = await synchronize_employee(session, settings, identity, profile, departments)
        await establish_session(request, response, redis, account)
        response.headers["location"] = saved["return_to"]
    except (AppError, ValidationError, IntegrityError) as failure:
        await session.rollback()
        failure_code = failure.code if isinstance(failure, AppError) else "invalid_feishu_identity"
        response.headers["location"] = "/login?feishu_error=" + failure_code
    return response
