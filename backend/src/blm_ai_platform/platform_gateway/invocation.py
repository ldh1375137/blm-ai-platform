"""个人Key及模型网关；超管共用公司预算，普通员工校验四层预算"""

import asyncio
from contextlib import aclosing
import hashlib
import hmac
import json
import re
import secrets
import time
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal, ROUND_UP
from typing import Annotated, Literal
from uuid import uuid4

import anyio
import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy.dialects.mysql import insert

from blm_ai_platform.platform_gateway.access import (
    Administrator, CURRENCIES, Database, Employee, Page, PathId, audit, author, common_filter,
    iso_date, lock_product, modification, now_utc, resource_snapshot, route_matches,
)
from blm_ai_platform.platform_gateway.access_models import company_budget, grant_budget, model_grant, model_product, model_route
from blm_ai_platform.platform_gateway.access_schemas import RevokeInput, VersionInput
from blm_ai_platform.platform_gateway.currency import load_currency, exchange_multiplier, converted_amount, currency_in_use
from blm_ai_platform.platform_gateway.credentials import decrypt_credential
from blm_ai_platform.platform_gateway.invocation_models import (
    key_account, key_command, price_rule, quota_bucket, subject_budget, usage_attempt, virtual_key,
)
from blm_ai_platform.platform_gateway.invocation_schemas import (
    CompletionInput, KeyInput, PriceInput, ReconcileInput, SubjectBudgetInput,
)
from blm_ai_platform.platform_gateway.model_client import ProviderConnection
from blm_ai_platform.platform_gateway.compat_schemas import CompatibleCompletionInput, CompatibleInput, ResponsesInput
from blm_ai_platform.platform_gateway.models import model_credential, model_provider, model_resource
from blm_ai_platform.shared.browser_auth import protect_browser_request, session_cookie_name
from blm_ai_platform.shared.context import get_request_context
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.authorization import require_capability,require_resource,log_allowed,log_users
from blm_ai_platform.auth_service.governance_models import key_budget,client_application,access_group


router = APIRouter(prefix="/api/v1", tags=["invocation-management"], dependencies=[Depends(protect_browser_request)])
compat_router = APIRouter(prefix="/v1", tags=["employee-model-api"])


def identifier():
    return secrets.randbelow(2**63 - 1) + 1


def key_view(row):
    return dict(id=str(row["id"]), public_id=row["public_id"], status=(
        "revoked" if row["status"] != 1 else "expired" if row["valid_until"] <= now_utc() else "active"),
        valid_until=iso_date(row["valid_until"]), scope="models:invoke",
        retrievable=False,app_id=str(row.get("app_id",0)),allowed_models=row.get("allowed_models") or [],access_group_id=str(row.get("access_group_id",0)))


class RevealKeyInput(BaseModel):
    proof: str = Field(min_length=32, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")


async def lock_key_account(session, actor):
    user_id = int(actor.id)
    await session.execute(insert(key_account).values(id=user_id, **author(actor))
                          .on_duplicate_key_update(id=key_account.c.id))
    return (await session.execute(sa.select(key_account).where(
        common_filter(key_account), key_account.c.id == user_id,
    ).with_for_update())).mappings().one()


@router.get("/virtual-key", summary="查看本人Key公开元数据，不返回摘要或明文")
async def my_key(actor: Employee, session: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    account = (await session.execute(sa.select(key_account).where(
        common_filter(key_account), key_account.c.id == int(actor.id),
    ))).mappings().one_or_none()
    row = (await session.execute(sa.select(virtual_key).where(
        common_filter(virtual_key), virtual_key.c.id == account["primary_key_id"],
    ))).mappings().one_or_none() if account else None
    return dict(version=account["lock_version"] if account else 0, key=key_view(row) if row else None)


@router.post("/virtual-key", summary="领取或立即轮换本人唯一Key，仅首次成功响应显示明文，丢失须再次显式轮换")
async def issue_key(body: KeyInput, actor: Employee, session: Database, request: Request, response: Response):
    if body.app_id:
        raise AppError(422,"application_key_endpoint","应用Key请通过应用接入独立管理")
    return await persist_key(body,actor,session,request,response)


async def persist_key(body,actor,session,request,response,application_key_id=None):
    require_capability(actor,"key:manage")
    response.headers.update({"Cache-Control": "no-store", "Pragma": "no-cache"})
    account = await lock_key_account(session, actor)
    previous = (await session.execute(sa.select(key_command).where(
        common_filter(key_command), key_command.c.user_id == int(actor.id),
        key_command.c.request_key == str(body.request_key),
    ))).mappings().one_or_none()
    payload = body.model_dump(mode="json")
    if previous:
        if previous["payload"] != payload:
            raise AppError(409, "key_command_conflict", "幂等标识已用于不同内容")
        return dict(secret=None, replayed=True, key_id=str(previous["key_id"]))
    until = body.valid_until.astimezone(UTC).replace(tzinfo=None, microsecond=0)
    if not now_utc() < until <= now_utc() + timedelta(days=366):
        raise AppError(422, "invalid_key_expiry", "有效期需晚于当前时间且不超过366天")
    current_id=account["primary_key_id"]
    if body.app_id:
        current_id=application_key_id or 0
        current=(await session.execute(sa.select(virtual_key).where(common_filter(virtual_key),
            virtual_key.c.id==current_id,virtual_key.c.app_id==body.app_id,
            virtual_key.c.user_id==int(actor.id)).with_for_update())).mappings().one_or_none() if current_id else None
        if body.action=="rotate" and (not current or current["lock_version"]!=body.version):
            raise AppError(409,"key_changed","应用Key已变化或不属于本人")
        if body.action=="issue" and (current_id or body.version):
            raise AppError(422,"invalid_key_operation","签发新应用Key不应指定已有Key或版本")
    elif account["lock_version"] != body.version:
        raise AppError(409, "key_changed", "个人Key已变化，请刷新")
    if body.action == "issue" and current_id:
        raise AppError(409, "key_already_issued", "已领取过Key，请使用显式轮换")
    if body.action == "rotate" and not current_id:
        raise AppError(409, "key_not_issued", "请先领取Key")
    if body.app_id:
        require_resource(actor,"app",body.app_id,"key_manage")
        app=await session.scalar(sa.select(client_application.c.id).where(common_filter(client_application),
            client_application.c.id==body.app_id,client_application.c.status==1).with_for_update(read=True))
        if not app:raise AppError(403,"application_unavailable","应用已停用")
    if body.access_group_id:
        group=(await session.execute(sa.select(access_group).where(common_filter(access_group),
            access_group.c.id==body.access_group_id,access_group.c.user_id==int(actor.id),
            access_group.c.status==1,access_group.c.valid_until>=until).with_for_update(read=True))).mappings().one_or_none()
        if not group:raise AppError(403,"access_group_denied","访问组不属于本人、已停用或有效期短于Key")
    policy=await load_currency(session,locked=True)
    parent=await session.scalar(sa.select(company_budget.c.monthly_limit).where(common_filter(company_budget),
        company_budget.c.currency==policy["currency"],company_budget.c.status==1).with_for_update()) if actor.admin else await session.scalar(
        sa.select(subject_budget.c.monthly_limit).where(common_filter(subject_budget),subject_budget.c.scope==3,
        subject_budget.c.subject_id==int(actor.id),subject_budget.c.status==1,subject_budget.c.currency==policy["currency"]).with_for_update())
    limit=body.monthly_limit if body.monthly_limit is not None else parent or Decimal(0)
    if limit>(parent or 0):raise AppError(403,"key_budget_exceeded","Key额度不得超过所属员工预算")
    if current_id:
        await session.execute(virtual_key.update().where(virtual_key.c.id == current_id).values(
            status=2, secret_ciphertext=None, **modification(actor),
        ))
    key_id, public_id = identifier(), uuid4().hex
    budget_subject_id=await session.scalar(sa.select(virtual_key.c.budget_subject_id).where(
        common_filter(virtual_key),virtual_key.c.id==current_id)) if current_id else key_id
    secret = "vk_blm_" + public_id + "." + secrets.token_urlsafe(32)
    await session.execute(virtual_key.insert().values(
        id=key_id, user_id=int(actor.id), public_id=public_id, secret_digest=hashlib.sha256(secret.encode()).hexdigest(),
        secret_ciphertext=None,
        status=1, valid_until=until, app_id=body.app_id,allowed_models=sorted(set(body.allowed_models)),
        key_type=1,allowed_resources=[],access_group_id=body.access_group_id,budget_subject_id=budget_subject_id or current_id or key_id, **author(actor),
    ))
    await session.execute(key_budget.insert().values(id=identifier(),key_id=key_id,currency=policy["currency"],
        monthly_limit=limit,rpm=body.rpm,tpm=body.tpm,max_concurrency=1,status=1,**author(actor)))
    if not body.app_id:
        await session.execute(key_account.update().where(key_account.c.id == int(actor.id)).values(
            primary_key_id=key_id, **modification(actor),
        ))
    await session.execute(key_command.insert().values(
        id=identifier(), user_id=int(actor.id), request_key=str(body.request_key), key_id=key_id, payload=payload, **author(actor),
    ))
    await audit(session, request, actor, "key:" + body.action, key_id, {"public_id": public_id})
    await session.commit()
    return dict(secret=secret, replayed=False, key_id=str(key_id))


class ApplicationKeyInput(KeyInput):
    key_id: int = Field(default=0,ge=0,le=2**63-1)


@router.get("/application-keys", summary="分页查看应用Key公开元数据")
async def application_keys(app_id: Annotated[int,Query(gt=0,le=2**63-1)],actor:Employee,session:Database,response:Response,page:Page=1):
    require_capability(actor,"key:manage")
    require_resource(actor,"app",app_id,"key_manage")
    response.headers["Cache-Control"]="no-store"
    cond=[common_filter(virtual_key),virtual_key.c.app_id==app_id]
    rows=(await session.execute(sa.select(virtual_key).where(*cond).order_by(virtual_key.c.id.desc())
        .offset((page-1)*10).limit(10))).mappings().all()
    return dict(items=[dict(**key_view(v),user_id=str(v["user_id"]),version=v["lock_version"]) for v in rows],
        total=await session.scalar(sa.select(sa.func.count()).select_from(virtual_key).where(*cond)),page=page)


@router.post("/application-keys", summary="独立签发或轮换本人持有的应用模型Key，明文只返回一次")
async def issue_application_key(body:ApplicationKeyInput,actor:Employee,session:Database,request:Request,response:Response):
    if not body.app_id:raise AppError(422,"application_required","请选择应用")
    return await persist_key(body,actor,session,request,response,body.key_id)


@router.post("/application-keys/{key_id}/revoke", summary="按应用授权范围回收Key，保留历史用量")
async def revoke_application_key(key_id:PathId,body:RevokeInput,actor:Employee,session:Database,request:Request):
    require_capability(actor,"key:manage")
    row=(await session.execute(sa.select(virtual_key).where(common_filter(virtual_key),virtual_key.c.id==key_id)
        .with_for_update())).mappings().one_or_none()
    if not row or not row["app_id"]:raise AppError(404,"key_missing","应用Key不存在")
    require_resource(actor,"app",row["app_id"],"key_manage")
    if row["lock_version"]!=body.version:raise AppError(409,"key_changed","Key已变化，请刷新")
    await session.execute(virtual_key.update().where(virtual_key.c.id==key_id).values(status=2,secret_ciphertext=None,**modification(actor)))
    await audit(session,request,actor,"key:application-revoke",key_id,{"app_id":str(row["app_id"]),"reason":body.reason})
    await session.commit()
    return {"status":"revoked"}


@router.post("/virtual-key/reveal", summary="已停用Key明文回看；遗失后须轮换")
async def reveal_key(body: RevealKeyInput, actor: Employee, session: Database, request: Request, response: Response):
    raise AppError(410, "key_reveal_retired", "Key仅在签发时显示一次，遗失请轮换")

@router.post("/virtual-key/revoke", summary="本人撤销当前Key，不注销浏览器会话或清空预算")
async def revoke_key(body: VersionInput, actor: Employee, session: Database, request: Request):
    require_capability(actor,"key:manage")
    account = await lock_key_account(session, actor)
    if account["lock_version"] != body.version or not account["primary_key_id"]:
        raise AppError(409, "key_changed", "个人Key已变化，请刷新")
    await session.execute(virtual_key.update().where(virtual_key.c.id == account["primary_key_id"]).values(
        status=2, secret_ciphertext=None, **modification(actor),
    ))
    await session.execute(key_account.update().where(key_account.c.id == int(actor.id)).values(**modification(actor)))
    await audit(session, request, actor, "key:revoke", account["primary_key_id"], {})
    await session.commit()
    return {"status": "revoked"}


async def key_identity(request: Request, session: Database):
    authorization = request.headers.get("Authorization", "")
    match = re.fullmatch(r"Bearer (vk_blm_([a-f0-9]{32})\.[A-Za-z0-9_-]{43})", authorization)
    if not match:
        raise AppError(401, "invalid_virtual_key", "需要有效的个人Bearer Key")
    row = (await session.execute(sa.select(virtual_key).where(
        common_filter(virtual_key), virtual_key.c.public_id == match[2],
    ))).mappings().one_or_none()
    digest = hashlib.sha256(match[1].encode()).hexdigest()
    if row is None or not hmac.compare_digest(row["secret_digest"], digest):
        raise AppError(401, "invalid_virtual_key", "个人Key不可用")
    account = (await session.execute(sa.select(key_account).where(
        common_filter(key_account), key_account.c.id == row["user_id"],
    ))).mappings().one_or_none()
    if row["status"] != 1 or row["valid_until"] <= now_utc() or not row["app_id"] and (not account or account["primary_key_id"] != row["id"]):
        raise AppError(401, "invalid_virtual_key", "个人Key已撤销、轮换或过期")
    actor = await request.app.state.internal_client.get_key_principal(row["user_id"])
    await session.rollback()
    return actor, dict(row)


KeyIdentity = Annotated[tuple, Depends(key_identity)]


@router.get("/admin/virtual-keys", summary="管理员分页查询Key元数据，不读取或返回个人Key摘要及明文")
async def company_keys(actor: Administrator, session: Database, request: Request, page: Page = 1,
                       user_id: Annotated[int | None, Query(gt=0, le=2**63 - 1)] = None,
                       public_id: Annotated[str, Query(max_length=32, pattern=r"^[a-f0-9]*$")] = "",
                       status: Literal["", "active", "expired", "revoked"] = ""):
    conditions = [common_filter(key_account), common_filter(virtual_key)]
    if not actor.admin:conditions.append(virtual_key.c.user_id.in_([int(actor.id)]+actor.management_user_ids))
    if user_id is not None:
        conditions.append(key_account.c.id == user_id)
    if public_id:
        conditions.append(virtual_key.c.public_id.startswith(public_id, autoescape=True))
    now = now_utc()
    if status == "revoked":
        conditions.append(virtual_key.c.status != 1)
    elif status == "expired":
        conditions.extend([virtual_key.c.status == 1, virtual_key.c.valid_until <= now])
    elif status == "active":
        conditions.extend([virtual_key.c.status == 1, virtual_key.c.valid_until > now])
    source = key_account.join(virtual_key, key_account.c.primary_key_id == virtual_key.c.id)
    total = await session.scalar(sa.select(sa.func.count()).select_from(source).where(*conditions))
    last_used = sa.select(sa.func.max(usage_attempt.c.create_date)).where(
        common_filter(usage_attempt), usage_attempt.c.key_id == virtual_key.c.id).scalar_subquery()
    rows = (await session.execute(sa.select(
        key_account.c.id.label("user_id"), key_account.c.lock_version.label("account_version"),
        virtual_key.c.id, virtual_key.c.public_id, virtual_key.c.status, virtual_key.c.valid_until,
        virtual_key.c.secret_ciphertext.is_not(None).label("retrievable"),
        virtual_key.c.create_date, last_used.label("last_used_at"),
    ).select_from(source).where(*conditions).order_by(virtual_key.c.create_date.desc(), virtual_key.c.id.desc())
        .offset((page - 1) * 10).limit(10))).mappings().all()
    cookie = request.cookies.get(session_cookie_name(request.app.state.settings.environment), "")
    owners = await request.app.state.internal_client.get_key_owners(SecretStr(cookie),
        [row["user_id"] for row in rows]) if rows else []
    by_user = {owner.user_id: owner.model_dump(exclude={"user_id"}) for owner in owners}
    return dict(items=[dict(user_id=str(row["user_id"]), version=row["account_version"], key=key_view(row),
        employee=by_user.get(str(row["user_id"])), created_at=iso_date(row["create_date"]),
        last_used_at=iso_date(row["last_used_at"]))
                       for row in rows], total=total, page=page, page_size=10)


@router.post("/admin/virtual-keys/{user_id}/revoke", summary="管理员带原因撤销指定员工当前Key，不读取其明文")
async def admin_revoke_key(user_id: PathId, body: RevokeInput, actor: Administrator, session: Database, request: Request):
    cookie=request.cookies.get(session_cookie_name(request.app.state.settings.environment),"")
    await request.app.state.internal_client.get_browser_principal(SecretStr(cookie),user_id)
    account = (await session.execute(sa.select(key_account).where(common_filter(key_account),
        key_account.c.id == user_id).with_for_update())).mappings().one_or_none()
    if not account or not account["primary_key_id"]:
        raise AppError(404, "key_missing", "员工尚未领取Key")
    if account["lock_version"] != body.version:
        raise AppError(409, "key_changed", "Key已变化，请刷新")
    await session.execute(virtual_key.update().where(virtual_key.c.id == account["primary_key_id"]).values(
        status=2, secret_ciphertext=None, **modification(actor)))
    await session.execute(key_account.update().where(key_account.c.id == user_id).values(**modification(actor)))
    await audit(session, request, actor, "key:admin-revoke", account["primary_key_id"], {"reason": body.reason})
    await session.commit()
    return {"status": "revoked"}


@router.get("/admin/invocation-budgets", summary="平台管理员查看部门及员工跨模型月度预算")
async def list_subject_budgets(actor: Administrator, session: Database, request: Request, response: Response, page: Page = 1):
    response.headers["Cache-Control"] = "no-store"
    cond=[common_filter(subject_budget)]
    if not actor.admin:cond.append(sa.or_(sa.and_(subject_budget.c.scope==2,subject_budget.c.subject_id.in_(actor.management_department_ids)),
        sa.and_(subject_budget.c.scope==3,subject_budget.c.subject_id.in_(actor.management_user_ids)),
        sa.and_(subject_budget.c.scope==5,subject_budget.c.subject_id.in_([int(v["resource_id"]) for v in actor.resource_access if v["resource_type"]=="app" and v["action"]=="manage_access" and v["environment"]==actor.environment]))))
    total = await session.scalar(sa.select(sa.func.count()).select_from(subject_budget).where(*cond))
    rows = (await session.execute(sa.select(subject_budget).where(*cond)
        .order_by(subject_budget.c.id.desc()).offset((page - 1) * 10).limit(10))).mappings().all()
    cookie = request.cookies.get(session_cookie_name(request.app.state.settings.environment), "")
    names = await request.app.state.internal_client.get_budget_subjects(SecretStr(cookie),
        [row["subject_id"] for row in rows if row["scope"] == 3],
        [row["subject_id"] for row in rows if row["scope"] == 2]) if rows else {}
    app_ids=[row["subject_id"] for row in rows if row["scope"]==5]
    app_names={str(i):name for i,name in (await session.execute(sa.select(client_application.c.id,client_application.c.name).where(
        common_filter(client_application),client_application.c.id.in_(app_ids)))).all()} if app_ids else {}
    return dict(items=[dict(id=str(row["id"]), scope=row["scope"], subject_id=str(row["subject_id"]),
        subject_name=(app_names if row["scope"]==5 else names.get("departments" if row["scope"] == 2 else "users", {})).get(str(row["subject_id"]), ""),
        currency={1: "CNY", 2: "USD"}[row["currency"]], monthly_limit=str(row["monthly_limit"]),
        status=row["status"], version=row["lock_version"]) for row in rows], total=total, page=page, page_size=10)


@router.get("/budget-currency", summary="读取统一预算币种及自动获取的ECB最新参考汇率")
async def read_budget_currency(actor: Employee, session: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    policy = await load_currency(session)
    return dict(currency={1: "CNY", 2: "USD"}[policy["currency"]], usd_cny=str(policy["usd_cny"]),
        source=policy["source"], version=policy["lock_version"], currency_locked=await currency_in_use(session),
        rate_date=policy["rate_date"], fetched_at=policy["fetched_at"], rate_available=policy["rate_available"])


@router.put("/admin/invocation-budgets", summary="显式设置部门或员工跨模型上限，不重置历史用量")
async def save_subject_budget(body: SubjectBudgetInput, actor: Administrator, session: Database, request: Request):
    policy = await load_currency(session, locked=True)
    if CURRENCIES[body.currency] != policy["currency"]:
        raise AppError(422, "budget_currency_mismatch", "部门和员工预算必须使用统一预算币种")
    if body.scope==2 and not actor.admin and body.subject_id not in actor.management_department_ids:
        raise AppError(403,"budget_scope_denied","部门不在管理范围")
    if body.scope==5:
        require_resource(actor,"app",body.subject_id,"manage_access")
        if not await session.scalar(sa.select(client_application.c.id).where(common_filter(client_application),client_application.c.id==body.subject_id)):
            raise AppError(404,"app_missing","应用不存在")
    if body.scope == 3:
        target=await request.app.state.internal_client.get_key_principal(body.subject_id)
        if not actor.admin and int(target.id) not in actor.management_user_ids and int(target.department_id) not in actor.management_department_ids:
            raise AppError(403,"budget_scope_denied","员工不在管理范围")
    code = CURRENCIES[body.currency]
    await session.execute(insert(subject_budget).values(
        id=identifier(), scope=body.scope, subject_id=body.subject_id, currency=code, **author(actor),
    ).on_duplicate_key_update(id=subject_budget.c.id))
    row = (await session.execute(sa.select(subject_budget).where(
        common_filter(subject_budget), subject_budget.c.scope == body.scope,
        subject_budget.c.subject_id == body.subject_id, subject_budget.c.currency == code,
    ).with_for_update())).mappings().one()
    if row["lock_version"] != body.version:
        raise AppError(409, "budget_changed", "预算规则已变化，请刷新")
    await session.execute(subject_budget.update().where(subject_budget.c.id == row["id"]).values(
        monthly_limit=body.monthly_limit, status=body.status, **modification(actor),
    ))
    await audit(session, request, actor, "invocation:budget", row["id"], body.model_dump(mode="json"))
    await session.commit()
    return {"version": body.version + 1}


@router.get("/admin/invocation-prices", summary="查看当前发布路由费率，不提供默认费率")
async def list_prices(actor: Administrator, session: Database, page: Page = 1):
    rows = (await session.execute(sa.select(price_rule).where(common_filter(price_rule))
        .order_by(price_rule.c.id.desc()).offset((page - 1) * 10).limit(10))).mappings().all()
    return dict(items=[dict(id=str(row["id"]), route_id=str(row["route_id"]),
        currency={1: "CNY", 2: "USD"}[row["currency"]], input_per_million=str(row["input_per_million"]),
        output_per_million=str(row["output_per_million"]), reserve_per_call=str(row["reserve_per_call"]),
        max_output_tokens=row["max_output_tokens"], status=row["status"], source=row["source"],
        version=row["lock_version"]) for row in rows], page=page)


@router.put("/admin/invocation-prices/{route_id}", summary="设置路由估算费率；调用前自动计算冻结金额，历史调用保留旧快照")
async def save_price(route_id: PathId, body: PriceInput, actor: Administrator, session: Database, request: Request):
    route = (await session.execute(sa.select(model_route).where(
        common_filter(model_route), model_route.c.id == route_id,
    ))).mappings().one_or_none()
    if route is None:
        raise AppError(404, "route_missing", "发布版本不存在")
    await session.rollback()
    await lock_product(session, route["product_id"])
    source = await resource_snapshot(session, route["resource_id"], locked=True)
    if not route_matches(route, source):
        raise AppError(409, "deployment_changed", "发布部署已变化，请先重新发布")
    await session.execute(insert(price_rule).values(id=identifier(), route_id=route_id, **author(actor))
                          .on_duplicate_key_update(id=price_rule.c.id))
    row = (await session.execute(sa.select(price_rule).where(
        common_filter(price_rule), price_rule.c.route_id == route_id,
    ).with_for_update())).mappings().one()
    if row["lock_version"] != body.version:
        raise AppError(409, "price_changed", "费率已变化，请刷新")
    await session.execute(price_rule.update().where(price_rule.c.id == row["id"]).values(
        currency=CURRENCIES[body.currency], input_per_million=body.input_per_million,
        output_per_million=body.output_per_million, reserve_per_call=0,
        max_output_tokens=body.max_output_tokens, status=body.status, source=body.source, **modification(actor),
    ))
    await audit(session, request, actor, "invocation:price", row["id"], body.model_dump(mode="json"))
    await session.commit()
    return {"version": body.version + 1}


async def resolve_grant(session, actor, product, *, locked=False):
    from blm_ai_platform.shared.authorization import resource_allowed
    if resource_allowed(actor, "model", product["id"], "invoke"):
        route = (await session.execute(sa.select(model_route).where(
            common_filter(model_route), model_route.c.id == product["published_route_id"],
            model_route.c.product_id == product["id"],
        ))).mappings().one_or_none()
        if product["status"] != 1 or route is None:
            raise AppError(403, "model_not_authorized", "模型已停用或尚未发布")
        source = await resource_snapshot(session, route["resource_id"], locked=locked)
        if not route_matches(route, source):
            raise AppError(403, "model_not_authorized", "模型部署已变化，请重新发布")
        price = (await session.execute(sa.select(price_rule).where(
            common_filter(price_rule), price_rule.c.route_id == route["id"], price_rule.c.status == 1,
        ))).mappings().one_or_none()
        if price is None:
            raise AppError(403, "price_not_configured", "模型费率未配置或已停用")
        grant = dict(id=0, currency=(await load_currency(session))["currency"])
        # 历史额度只收窄角色授权，不能独立授予模型资格
        if not actor.admin:
            previous = sa.select(model_grant.c.id, grant_budget.c.monthly_limit, grant_budget.c.currency).join(
                grant_budget, grant_budget.c.grant_id == model_grant.c.id).where(
                common_filter(model_grant), common_filter(grant_budget), model_grant.c.user_id == int(actor.id),
                model_grant.c.product_id == product["id"], model_grant.c.status == 1,
                model_grant.c.valid_from <= now_utc(), model_grant.c.valid_until > now_utc())
            cap = (await session.execute(previous.with_for_update() if locked else previous)).mappings().one_or_none()
            if cap:
                grant.update(cap)
        return grant, route
    raise AppError(403, "model_not_authorized", "当前角色未授权此模型")


async def budget_limits(session, actor, product, grant, *, locked=False):
    policy = await load_currency(session, locked=locked)
    if grant["currency"] != policy["currency"]:
        raise AppError(403, "budget_currency_mismatch", "模型授权币种与统一预算币种不一致，请重新申请")
    statements = [sa.select(company_budget).where(common_filter(company_budget), company_budget.c.currency == grant["currency"])]
    if not actor.admin:
        for scope, subject in ((2, int(actor.department_id)), (3, int(actor.id))):
            statements.append(sa.select(subject_budget).where(common_filter(subject_budget), subject_budget.c.scope == scope,
                              subject_budget.c.subject_id == subject, subject_budget.c.currency == grant["currency"]))
    limits = []
    for statement in statements:
        row = (await session.execute(statement.with_for_update() if locked else statement)).mappings().one_or_none()
        if row is None or row["status"] != 1 or row["monthly_limit"] <= 0:
            raise AppError(403, "budget_not_configured", "公司同币种预算未配置或已停用" if actor.admin else "公司、当前部门或员工同币种预算未配置或已停用")
        limits.append(row["monthly_limit"])
    if "monthly_limit" in grant:
        limits.append(grant["monthly_limit"])
    return limits


@router.get("/virtual-key/test-context", summary="本人模型测试的只读预算及费率快照，不预占或调用厂商")
async def key_test_context(actor: Employee, session: Database, response: Response,
                           model: str = Query(min_length=1, max_length=300)):
    response.headers["Cache-Control"] = "no-store"
    product = (await session.execute(sa.select(model_product).where(
        common_filter(model_product), model_product.c.code == model,
    ))).mappings().one_or_none()
    if product is None:
        raise AppError(403, "model_not_authorized", "模型不可用或未获授权")
    grant, route = await resolve_grant(session, actor, product)
    limits = await budget_limits(session, actor, product, grant)
    price = (await session.execute(sa.select(price_rule).where(common_filter(price_rule),
        price_rule.c.route_id == route["id"],
        price_rule.c.status == 1,
    ))).mappings().one_or_none()
    if price is None or price["max_output_tokens"] < 1:
        raise AppError(403, "price_or_output_limit", "路由费率未配置、已停用或输出上限不可用")
    mode = await session.scalar(sa.select(model_resource.c.thinking_mode).where(
        common_filter(model_resource), model_resource.c.id == route["resource_id"]))
    if mode != 2:
        raise AppError(403, "unsupported_model_mode", "当前仅开放明确关闭思考的文本资源")
    period = datetime.now(timezone(timedelta(hours=8))).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    period = period.astimezone(UTC).replace(tzinfo=None)
    scopes = [(1, 0, 0)] if actor.admin else [(1, 0, 0), (2, int(actor.department_id), 0), (3, int(actor.id), 0)]
    if "monthly_limit" in grant:
        scopes.append((4, int(actor.id), product["id"]))
    remaining = []
    for (scope, subject, product_id), limit in zip(scopes, limits):
        bucket = (await session.execute(sa.select(quota_bucket).where(common_filter(quota_bucket),
            quota_bucket.c.scope == scope, quota_bucket.c.subject_id == subject,
            quota_bucket.c.product_id == product_id, quota_bucket.c.currency == grant["currency"],
            quota_bucket.c.period_start == period,
        ))).mappings().one_or_none()
        remaining.append(max(Decimal(0), limit - bucket["used_amount"] - bucket["reserved_amount"]) if bucket else limit)
    test_body = CompletionInput(model=model, messages=[{"role": "user", "content": "请回复 OK"}],
                                max_tokens=min(32, price["max_output_tokens"]))
    amount = converted_amount(automatic_reservation(provider_messages(test_body, route), test_body.max_tokens, price),
        exchange_multiplier(await load_currency(session), price["currency"]))
    return dict(remaining_amount=str(min(remaining)), reserve_per_call=str(amount),
                currency={1: "CNY", 2: "USD"}[grant["currency"]], max_tokens=min(32, price["max_output_tokens"]))


@compat_router.get("/models", summary="个人Key只列出已授权、部署有效且已配置预算及费率的逻辑模型")
async def available_models(identity: KeyIdentity, session: Database, response: Response):
    actor, key = identity
    response.headers["Cache-Control"] = "no-store"
    products = (await session.execute(sa.select(model_product).where(common_filter(model_product),
        model_product.c.status == 1).order_by(model_product.c.code))).mappings().all()
    result = []
    for product in products:
        if key.get("allowed_models") and product["code"] not in key["allowed_models"]:continue
        try:
            await key_policy(session,actor,key,product["code"])
            grant, route = await resolve_grant(session, actor, product)
            await budget_limits(session, actor, product, grant)
            price = (await session.execute(sa.select(price_rule).where(common_filter(price_rule),
                price_rule.c.route_id == route["id"],  price_rule.c.status == 1,
                price_rule.c.max_output_tokens > 0))).mappings().one_or_none()
            mode = await session.scalar(sa.select(model_resource.c.thinking_mode).where(
                common_filter(model_resource), model_resource.c.id == route["resource_id"]))
            if price:
                exchange_multiplier(await load_currency(session), price["currency"])
            if price and mode == 2:
                result.append(dict(id=product["code"], object="model", created=0, owned_by="blm"))
        except AppError as error:
            if error.status_code not in {403, 409} and error.code != "exchange_rate_unavailable":
                raise
    return dict(object="list", data=result)


async def key_policy(session,actor,key,model):
    require_capability(actor,"key:manage")
    if key["key_type"]!=1 or key["allowed_resources"]:
        raise AppError(403,"key_purpose_denied","当前入口仅支持模型用途Key")
    if key["access_group_id"]:
        group=(await session.execute(sa.select(access_group).where(common_filter(access_group),access_group.c.id==key["access_group_id"],
            access_group.c.status==1,access_group.c.user_id==int(actor.id),access_group.c.valid_until>now_utc()).with_for_update(read=True))).mappings().one_or_none()
        product_id=await session.scalar(sa.select(model_product.c.id).where(common_filter(model_product),model_product.c.code==model))
        if not group or not any(v["resource_type"]=="model" and str(v["resource_id"])==str(product_id) and v["action"]=="invoke" and v["environment"]==actor.environment for v in (group["resources"] or [])):
            raise AppError(403,"access_group_denied","模型不在有效访问组范围；空列表不授予访问")
    if key["allowed_models"] and model not in key["allowed_models"]:
        raise AppError(403,"key_model_denied","模型不在Key允许范围")
    if key["app_id"]:
        require_resource(actor,"app",key["app_id"],"key_manage")
        app=await session.scalar(sa.select(client_application.c.id).where(common_filter(client_application),
            client_application.c.id==key["app_id"],client_application.c.status==1).with_for_update(read=True))
        if not app:raise AppError(403,"application_unavailable","应用已停用")
    budget=(await session.execute(sa.select(key_budget).where(common_filter(key_budget),key_budget.c.key_id==key["id"],
        key_budget.c.status==1).with_for_update())).mappings().one_or_none()
    if not budget or budget["monthly_limit"]<=0:raise AppError(403,"key_budget_required","Key预算未配置或已停用")
    return budget


async def reserve(session, actor, key, body, request_key, request, *, fallback=False,
                  root_attempt_id=None, fallback_reason="", expected_route_id=None, agent_context=None):
    actor=await request.app.state.internal_client.get_key_principal(int(actor.id))
    product = (await session.execute(sa.select(model_product).where(
        common_filter(model_product), model_product.c.code == body.model,
    ))).mappings().one_or_none()
    if product is None:
        raise AppError(403, "model_not_authorized", "模型不可用或未获授权")
    await session.rollback()
    account = await lock_key_account(session, actor)
    if key is not None:
        current = (await session.execute(sa.select(virtual_key).where(
            common_filter(virtual_key), virtual_key.c.id == key["id"], virtual_key.c.status == 1,
            virtual_key.c.valid_until > now_utc(),
        ).with_for_update())).mappings().one_or_none()
        if not current or not current["app_id"] and account["primary_key_id"] != key["id"]:
            raise AppError(401, "invalid_virtual_key", "个人Key已失效")
        key=dict(current)
        key_limit=await key_policy(session,actor,key,body.model)
    product = await lock_product(session, product["id"])
    previous = await session.scalar(sa.select(usage_attempt.c.id).where(common_filter(usage_attempt),
        usage_attempt.c.user_id == int(actor.id), usage_attempt.c.request_key == request_key))
    if previous:
        raise AppError(409, "invocation_already_recorded", "该调用已记录；不重发厂商请求，请查询用量记录；正文不缓存")
    inflight = await session.scalar(sa.select(usage_attempt.c.id).where(common_filter(usage_attempt),
        usage_attempt.c.user_id == int(actor.id), usage_attempt.c.status == 1, usage_attempt.c.error_code == "").limit(1))
    recent = await session.scalar(sa.select(sa.func.count()).select_from(usage_attempt).where(common_filter(usage_attempt),
        usage_attempt.c.user_id == int(actor.id), usage_attempt.c.create_date > now_utc() - timedelta(minutes=1)))
    if inflight or recent >= 30:
        raise AppError(429, "invocation_rate_limited", "每位员工最多一个进行中请求，每分钟最多30次；未决请求请先核对")
    grant, route = await resolve_grant(session, actor, product, locked=True)
    route = dict(route)
    if fallback:
        if route["id"] != expected_route_id:
            raise AppError(409, "fallback_authorization_changed", "调用期间授权版本已变化，不切换新的发送范围")
        backup = route.get("fallback_snapshot")
        if not backup:
            raise AppError(503, "fallback_not_approved", "授权版本没有批准的备用部署")
        source = await resource_snapshot(session, backup["resource_id"], locked=True)
        if not route_matches(backup, source):
            raise AppError(409, "fallback_deployment_changed", "备用部署已变化，需要重新发布并申请")
        route.update({name: backup[name] for name in (
            "resource_id", "provider_id", "provider_code", "model_code", "base_url")})
    messages = provider_messages(body, route)
    native = isinstance(body, CompatibleInput)
    if (not native and len(messages) > 32) or sum(len(item["content"].encode("utf-8")) for item in messages) > (256000 if native else 32000):
        raise AppError(422, "model_context_too_large", "包含系统提示词及工具定义后输入超限，请缩短输入或新建会话" if native else
                       "包含模型系统提示词后，输入不得超过32条消息或32000字节，请缩短输入或新建会话")
    price = (await session.execute(sa.select(price_rule).where(common_filter(price_rule),
        price_rule.c.route_id == route["id"], price_rule.c.status == 1,

    ).with_for_update())).mappings().one_or_none()
    if price is None:
        raise AppError(403, "price_or_output_limit", "路由费率未配置、已停用或输出超过上限")
    price = dict(price)
    if fallback:
        backup_price = route["fallback_snapshot"]["price"]
        price.update(backup_price)
        price["currency"] = CURRENCIES[backup_price["currency"]]
    if native and body.max_tokens is None:
        body.set_output_limit(price["max_output_tokens"])
        messages = provider_messages(body, route)
    if body.max_tokens > price["max_output_tokens"]:
        raise AppError(403, "price_or_output_limit", "输出超过批准部署的上限")
    resource = (await session.execute(sa.select(model_resource).where(
        common_filter(model_resource), model_resource.c.id == route["resource_id"]).with_for_update())).mappings().one()
    if body.max_tokens > resource["debug_max_tokens"]:
        raise AppError(422, "model_output_limit", "输出Token超过该模型配置的官方上限")
    if native and isinstance(body, ResponsesInput):
        if route["provider_code"] != "deepseek" or route["model_code"] not in {"deepseek-flash", "deepseek-v4-pro"}:
            raise AppError(422, "responses_provider_unsupported", "Responses仅支持DeepSeek官方原生型号")
        thinking = (body.reasoning or {}).get("effort", "none") != "none"
        if resource["thinking_mode"] != (1 if thinking else 2):
            raise AppError(422, "unsupported_model_mode", "请求推理模式与已配置资源不一致")
    elif resource["thinking_mode"] != 2:
        raise AppError(403, "unsupported_model_mode", "当前仅开放明确关闭思考的文本资源")
    context_window = resource["context_window"]
    if native or fallback or context_window > 0:
        input_bound = len(json.dumps(messages, ensure_ascii=False).encode("utf-8")) + 64 * len(messages) + 256
        if context_window <= 0 or input_bound + body.max_tokens > context_window:
            raise AppError(422, "model_context_too_large", "须配置上下文窗口，且完整输入与输出上限不得超过该窗口")
    provider = (await session.execute(sa.select(model_provider).where(
        common_filter(model_provider), model_provider.c.id == route["provider_id"]).with_for_update())).mappings().one()
    credential = (await session.execute(sa.select(model_credential).where(common_filter(model_credential),
        model_credential.c.provider_id == route["provider_id"], model_credential.c.status == 1,
    ).with_for_update())).mappings().one_or_none()
    if credential is None:
        raise AppError(503, "model_credential_missing", "模型凭据未配置")
    connection = ProviderConnection(provider=route["provider_code"], provider_id=route["provider_id"],
        version=provider["lock_version"], base_url=route["base_url"], timeout_seconds=provider["timeout_seconds"],
        api_key=decrypt_credential(request.app.state.settings.model_credentials_master_key,
                                  credential["ciphertext"], credential["encryption_version"]))
    limits = await budget_limits(session, actor, product, grant, locked=True)
    period = datetime.now(timezone(timedelta(hours=8))).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    period = period.astimezone(UTC).replace(tzinfo=None)
    bucket_ids = []
    scopes = [(1, 0, 0)] if actor.admin else [(1, 0, 0), (2, int(actor.department_id), 0), (3, int(actor.id), 0)]
    if "monthly_limit" in grant:
        scopes.append((4, int(actor.id), product["id"]))
    policy = await load_currency(session, locked=True)
    multiplier = exchange_multiplier(policy, price["currency"])
    source_amount = automatic_reservation(messages, body.max_tokens, price)
    amount = converted_amount(source_amount, multiplier)
    if agent_context is not None:
        from blm_ai_platform.platform_gateway.agent_policy import reserve_task_budget
        input_bound = len(json.dumps(messages, ensure_ascii=False).encode()) + 64 * len(messages) + 256
        token_bound = input_bound + body.max_tokens
        await reserve_task_budget(session, actor, agent_context, route, amount, grant["currency"], token_bound)
    if key is not None:
        if key_limit["currency"]!=grant["currency"]:raise AppError(403,"key_currency_mismatch","Key预算币种不一致")
        scopes.append((6,key["budget_subject_id"] or key["id"],0));limits.append(key_limit["monthly_limit"])
        window=now_utc()-timedelta(minutes=1)
        key_attempts=(await session.execute(sa.select(usage_attempt).where(common_filter(usage_attempt),
            usage_attempt.c.key_id==key["id"],sa.or_(usage_attempt.c.create_date>window,usage_attempt.c.status==1)))).mappings().all()
        input_bound=len(json.dumps(messages,ensure_ascii=False).encode())+64*len(messages)+256
        token_bound=input_bound+body.max_tokens
        recent_attempts=[a for a in key_attempts if a["create_date"]>window]
        reserved_tokens=sum(int((a["price_snapshot"] or {}).get("token_bound",0)) if a["status"]==1 else a["prompt_tokens"]+a["completion_tokens"] for a in recent_attempts)
        if len(recent_attempts)>=key_limit["rpm"] or sum(a["status"]==1 for a in key_attempts)>=key_limit["max_concurrency"] or reserved_tokens+token_bound>key_limit["tpm"]:
            raise AppError(429,"key_rate_limited","Key请求数、Token数或并发超限")
        if key["app_id"]:
            app_limit=await session.scalar(sa.select(subject_budget.c.monthly_limit).where(common_filter(subject_budget),
                subject_budget.c.scope==5,subject_budget.c.subject_id==key["app_id"],subject_budget.c.status==1,
                subject_budget.c.currency==grant["currency"]).with_for_update())
            if not app_limit:raise AppError(403,"app_budget_required","应用预算尚未配置")
            scopes.append((5,key["app_id"],0));limits.append(app_limit)
    for (scope, subject, product_id), limit in zip(scopes, limits):
        await session.execute(insert(quota_bucket).values(id=identifier(), scope=scope, subject_id=subject,
            product_id=product_id, currency=grant["currency"], period_start=period, **author(actor))
            .on_duplicate_key_update(id=quota_bucket.c.id))
        bucket = (await session.execute(sa.select(quota_bucket).where(common_filter(quota_bucket),
            quota_bucket.c.scope == scope, quota_bucket.c.subject_id == subject, quota_bucket.c.product_id == product_id,
            quota_bucket.c.currency == grant["currency"], quota_bucket.c.period_start == period,
        ).with_for_update())).mappings().one()
        if bucket["used_amount"] + bucket["reserved_amount"] + amount > limit:
            raise AppError(429, "monthly_budget_exceeded", "公司当月可用预算不足" if actor.admin else "公司、部门、个人或模型当月可用预算不足")
        await session.execute(quota_bucket.update().where(quota_bucket.c.id == bucket["id"]).values(
            reserved_amount=quota_bucket.c.reserved_amount + amount, **modification(actor)))
        bucket_ids.append(bucket["id"])
    attempt_id = identifier()
    snapshot = dict(id=str(price["id"]), version=price["lock_version"], input_per_million=str(price["input_per_million"]),
        output_per_million=str(price["output_per_million"]), source=price["source"], basis="conservative_input_output_estimate",
        reservation_basis="utf8_bytes_plus_message_overhead_and_output_limit",
        exchange=dict(source_currency=price["currency"], currency=grant["currency"], multiplier=str(multiplier),
            usd_cny=str(policy["usd_cny"]), version=policy["lock_version"], source=policy["source"],
            rate_date=policy["rate_date"], fetched_at=policy["fetched_at"]))
    if agent_context is not None:
        snapshot["usage_kind"] = "agent"
    elif getattr(getattr(request, "state", None), "chat_usage_kind", None):
        snapshot["usage_kind"] = request.state.chat_usage_kind
    snapshot["token_bound"] = token_bound if key is not None or agent_context is not None else 0
    snapshot["routing"] = dict(requested_model=body.model, route_version=route["version"],
        actual_deployment=dict(resource_id=str(route["resource_id"]), provider_id=str(route["provider_id"]),
            provider_version=provider["lock_version"], provider=route["provider_code"], model=route["model_code"]),
        fallback_reason=fallback_reason, root_attempt_id=str(root_attempt_id or attempt_id), provider_request_id="")
    if getattr(body, "prompt_cache_key", None) is not None:
        snapshot["routing"]["client_cache_key_digest"] = hashlib.sha256(body.prompt_cache_key.encode()).hexdigest()
    await session.execute(usage_attempt.insert().values(id=attempt_id, user_id=int(actor.id),initiator_user_id=int(actor.id),execution_user_id=int(actor.id),
        app_id=key["app_id"] if key else 0,department_id=int(actor.department_id), key_id=key["id"] if key else 0, product_id=product["id"], grant_id=grant["id"],
        route_id=route["id"], request_key=request_key,
        payload_digest=hashlib.sha256(json.dumps(body.model_dump(), sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
        request_id=get_request_context(request).request_id, currency=grant["currency"], period_start=period,
        reserved_amount=amount, source_currency=price["currency"], source_reserved_amount=source_amount,
        price_snapshot=snapshot, bucket_ids=bucket_ids, **author(actor)))
    if agent_context is not None:
        from blm_ai_platform.platform_gateway.agent_delivery_models import operation
        linked = await session.execute(operation.update().where(operation.c.id == agent_context["operation_id"],
            operation.c.run_id == agent_context["run_id"], operation.c.status == 1,
            operation.c.attempt_id == 0).values(attempt_id=attempt_id))
        if linked.rowcount != 1:
            raise AppError(409, "agent_operation_changed", "模型步骤凭据已变化")
    await session.commit()
    return attempt_id, connection, route, snapshot


async def settle(session, attempt_id, actor, cost, *, usage=None, manual=False):
    row = (await session.execute(sa.select(usage_attempt).where(common_filter(usage_attempt),
        usage_attempt.c.id == attempt_id).with_for_update())).mappings().one()
    if row["status"] != 1:
        raise AppError(409, "attempt_already_settled", "调用已结算，不可重复扣减")
    budget_cost = converted_amount(cost, (row["price_snapshot"] or {}).get("exchange", {}).get("multiplier", "1"))
    for bucket_id in row["bucket_ids"]:
        bucket = (await session.execute(sa.select(quota_bucket).where(common_filter(quota_bucket),
            quota_bucket.c.id == bucket_id).with_for_update())).mappings().one()
        if bucket["reserved_amount"] < row["reserved_amount"]:
            raise AppError(409, "reservation_inconsistent", "预算预占不一致，需核对")
        await session.execute(quota_bucket.update().where(quota_bucket.c.id == bucket_id).values(
            reserved_amount=quota_bucket.c.reserved_amount - row["reserved_amount"],
            used_amount=quota_bucket.c.used_amount + budget_cost, **modification(actor)))
    values = dict(status=3 if manual else 2, cost_amount=budget_cost, source_cost_amount=cost, **modification(actor))
    if usage:
        values.update(prompt_tokens=usage.prompt_tokens, completion_tokens=usage.completion_tokens)
    await session.execute(usage_attempt.update().where(usage_attempt.c.id == attempt_id).values(**values))
    return row


@compat_router.post("/chat/completions", summary="个人Key文本及客户端函数工具调用，支持SSE及批准的备用部署")
async def completion(body: CompatibleCompletionInput, identity: KeyIdentity, session: Database, request: Request, response: Response):
    from blm_ai_platform.platform_gateway.compatibility import invoke
    return await invoke(body, identity, session, request, response, responses=False)


@compat_router.post("/responses", summary="个人Key原生无状态Responses，支持客户端function及apply_patch工具")
async def responses(body: ResponsesInput, identity: KeyIdentity, session: Database, request: Request, response: Response):
    from blm_ai_platform.platform_gateway.compatibility import invoke
    return await invoke(body, identity, session, request, response, responses=True)


@compat_router.post("/responses/compact", summary="无状态网关不提供服务端压缩")
async def unsupported_compaction(identity: KeyIdentity):
    raise AppError(501, "compaction_not_supported", "网关不提供服务端压缩，请在客户端管理并重传上下文")


@compat_router.get("/responses/{response_id}", summary="无状态网关不保存Responses正文")
async def unsupported_stored_response(response_id: str, identity: KeyIdentity):
    raise AppError(501, "stored_response_not_supported", "网关不保存Responses正文，请在客户端保留上下文")


def usage_conditions(actor, *, admin, department_ids=None, days=None, currency=None):
    conditions = [common_filter(usage_attempt)]
    if department_ids is not None:
        conditions.append(usage_attempt.c.department_id.in_(department_ids))
    elif not admin:
        conditions.append(usage_attempt.c.user_id == int(actor.id))
    if admin:
        users=log_users(actor,"cost")
        departments=[int(v) for scope in actor.log_access if scope["data_kind"]=="cost" for v in scope.get("departments",[]) if str(v).isdigit()]
        if "*" not in users:conditions.append(sa.or_(usage_attempt.c.user_id.in_([int(actor.id)]+[int(v) for v in users if v.isdigit()]),usage_attempt.c.department_id.in_(departments)))
    if currency:
        conditions.append(usage_attempt.c.currency == CURRENCIES[currency])
    if days:
        today = (now_utc() + timedelta(hours=8)).date()
        start = datetime.combine(today - timedelta(days=days - 1), datetime.min.time()) - timedelta(hours=8)
        end = datetime.combine(today + timedelta(days=1), datetime.min.time()) - timedelta(hours=8)
        conditions.extend([usage_attempt.c.create_date >= start, usage_attempt.c.create_date < end])
    return conditions


async def usage_trend(actor, session, days, currency, *, department_ids=None):
    conditions = usage_conditions(actor, admin=True, department_ids=department_ids, days=days, currency=currency)
    day = sa.func.date(sa.func.date_add(usage_attempt.c.create_date, sa.text("INTERVAL 8 HOUR")))
    settled = usage_attempt.c.status.in_([2, 3])
    rows = (await session.execute(sa.select(
        day.label("day"), sa.func.count().label("calls"),
        sa.func.sum(usage_attempt.c.prompt_tokens).label("input_tokens"),
        sa.func.sum(usage_attempt.c.completion_tokens).label("output_tokens"),
        sa.func.sum(sa.case((settled, usage_attempt.c.cost_amount), else_=0)).label("cost"),
        sa.func.sum(sa.case((usage_attempt.c.status == 1, usage_attempt.c.reserved_amount), else_=0)).label("pending"),
        sa.func.sum(sa.case((usage_attempt.c.status == 1, 1), else_=0)).label("pending_calls"),
    ).where(*conditions).group_by(day))).mappings().all()
    by_day = {str(row["day"]): row for row in rows}
    today = (now_utc() + timedelta(hours=8)).date()
    points = []
    cumulative = Decimal(0)
    for offset in range(days):
        date = str(today - timedelta(days=days - 1 - offset))
        row = by_day.get(date, {})
        cost = Decimal(row.get("cost", 0))
        cumulative += cost
        points.append(dict(date=date, calls=int(row.get("calls", 0)),
            input_tokens=int(row.get("input_tokens", 0)), output_tokens=int(row.get("output_tokens", 0)),
            cost=str(cost), cumulative_cost=str(cumulative), pending=str(row.get("pending", 0)),
            pending_calls=int(row.get("pending_calls", 0))))
    return dict(days=days, currency=currency, timezone="Asia/Shanghai", points=points)


@router.get("/admin/model-usage/trend", summary="公司近7或30天按日统计，成本按币种分别汇总")
async def company_usage_trend(actor: Administrator, session: Database,
                              days: Literal["7", "30"] = "7", currency: Literal["CNY", "USD"] = "CNY"):
    return await usage_trend(actor, session, int(days), currency)


@router.get("/admin/model-usage/by-application", summary="按应用汇总授权可见的模型费用")
async def application_usage_breakdown(actor: Administrator, session: Database, page: Page = 1,
                                      days: Literal["7", "30"] = "7", currency: Literal["CNY", "USD"] = "CNY"):
    scope = usage_conditions(actor, admin=True, days=int(days), currency=currency)
    pending = usage_attempt.c.status == 1
    grouped = sa.select(usage_attempt.c.app_id, sa.func.count().label("attempts"),
        sa.func.sum(sa.case((usage_attempt.c.status.in_([2, 3]), usage_attempt.c.cost_amount), else_=0)).label("settled"),
        sa.func.sum(sa.case((pending, usage_attempt.c.reserved_amount), else_=0)).label("reserved"),
        sa.func.count(sa.case((pending, 1))).label("pending_attempts"),
    ).where(*scope, usage_attempt.c.app_id > 0).group_by(usage_attempt.c.app_id).subquery()
    total = await session.scalar(sa.select(sa.func.count()).select_from(grouped))
    rows = (await session.execute(sa.select(grouped).order_by(grouped.c.settled.desc(), grouped.c.app_id)
        .offset((page - 1) * 10).limit(10))).mappings().all()
    return dict(items=[dict(app_id=str(row["app_id"]), attempts=row["attempts"],
        settled=str(row["settled"]), reserved=str(row["reserved"]), pending_attempts=row["pending_attempts"])
        for row in rows], total=total, page=page, page_size=10)


@router.get("/department/model-usage/trend", summary="管理部门近7或30天按日统计")
async def department_usage_trend(actor: Employee, session: Database,
                                 days: Literal["7", "30"] = "7", currency: Literal["CNY", "USD"] = "CNY"):
    if 2 not in actor.role_ids or not actor.managed_department_ids:
        raise AppError(403, "department_usage_forbidden", "仅部门负责人可查看管理部门员工用量")
    return await usage_trend(actor, session, int(days), currency,
                             department_ids=[int(value) for value in actor.managed_department_ids])


async def usage_page(actor, session, page, request, *, admin, department_ids=None, days=None, currency=None):
    conditions = usage_conditions(actor, admin=admin, department_ids=department_ids, days=days, currency=currency)
    total = await session.scalar(sa.select(sa.func.count()).select_from(usage_attempt).where(*conditions))
    rows = (await session.execute(sa.select(usage_attempt).where(*conditions).order_by(
        usage_attempt.c.create_date.desc(), usage_attempt.c.id.desc())
        .offset((page - 1) * 10).limit(10))).mappings().all()
    cookie = request.cookies.get(session_cookie_name(request.app.state.settings.environment), "")
    user_names = await request.app.state.internal_client.get_usage_user_names(SecretStr(cookie),
        list({row["user_id"] for row in rows})) if rows else {}
    product_ids = {row["product_id"] for row in rows}
    products = (await session.execute(sa.select(model_product.c.id, model_product.c.name).where(
        model_product.c.tenant_id == 0, model_product.c.id.in_(product_ids)))).all() if product_ids else []
    product_names = {product_id: name for product_id, name in products}
    return dict(items=[dict(id=str(row["id"]), user_id=str(row["user_id"]), department_id=str(row["department_id"]),
        usage_kind=(row["price_snapshot"] or {}).get("usage_kind", ""),
        user_name=user_names.get(str(row["user_id"]), ""), product_name=product_names.get(row["product_id"], ""),
        product_id=str(row["product_id"]), route_id=str(row["route_id"]), request_key=row["request_key"],
        status={1: "pending_reconciliation", 2: "settled", 3: "reconciled"}[row["status"]],
        currency={1: "CNY", 2: "USD"}[row["currency"]], reserved_amount=str(row["reserved_amount"]),
        cost_amount=str(row["cost_amount"]), source_currency={1: "CNY", 2: "USD"}[row["source_currency"]],
        source_cost_amount=str(row["source_cost_amount"]), source_reserved_amount=str(row["source_reserved_amount"]),
        exchange=(row["price_snapshot"] or {}).get("exchange"), prompt_tokens=row["prompt_tokens"], completion_tokens=row["completion_tokens"],
        routing=(row["price_snapshot"] or {}).get("routing"),
        error_code=row["error_code"], version=row["lock_version"], created_at=iso_date(row["create_date"])) for row in rows],
        total=total, page=page, page_size=10)


@router.get("/model-usage", summary="本人用量元数据，费用为估算，不保存聊天正文")
async def my_usage(actor: Employee, session: Database, request: Request, page: Page = 1):
    return await usage_page(actor, session, page, request, admin=False)


@router.get("/admin/model-usage", summary="管理员查询公司用量与待核对调用")
async def company_usage(actor: Administrator, session: Database, request: Request, page: Page = 1,
                        days: Literal["7", "30"] | None = None, currency: Literal["CNY", "USD"] | None = None):
    return await usage_page(actor, session, page, request, admin=True, days=int(days) if days is not None else None, currency=currency)


@router.get("/department/model-usage", summary="部门负责人查询明确管理部门的员工用量")
async def department_usage(actor: Employee, session: Database, request: Request, page: Page = 1,
                           days: Literal["7", "30"] | None = None, currency: Literal["CNY", "USD"] | None = None):
    if 2 not in actor.role_ids or not actor.managed_department_ids:
        raise AppError(403, "department_usage_forbidden", "仅部门负责人可查看管理部门员工用量")
    return await usage_page(actor, session, page, request, admin=False, days=int(days) if days is not None else None, currency=currency,
                            department_ids=[int(value) for value in actor.managed_department_ids])


@router.post("/admin/model-usage/{attempt_id}/reconcile", summary="管理员依据厂商记录核对不确定用量，释放原预占并只结算一次")
async def reconcile(attempt_id: PathId, body: ReconcileInput, actor: Administrator, session: Database, request: Request):
    row = (await session.execute(sa.select(usage_attempt).where(common_filter(usage_attempt),
        usage_attempt.c.id == attempt_id).with_for_update())).mappings().one_or_none()
    if row is None:
        raise AppError(404, "attempt_missing", "调用记录不存在")
    if not log_allowed(actor,"cost",row["user_id"],row["department_id"]):raise AppError(403,"usage_scope_denied","费用记录不在授权范围")
    if row["lock_version"] != body.version or row["status"] != 1:
        raise AppError(409, "attempt_changed", "记录已处理或已变化，请刷新")
    if not row["error_code"] and row["create_date"] > now_utc() - timedelta(minutes=5):
        raise AppError(409, "attempt_still_running", "调用可能仍在进行，至少等待5分钟并核对厂商记录")
    await settle(session, attempt_id, actor, body.cost_amount, manual=True)
    await audit(session, request, actor, "invocation:reconcile", attempt_id, body.model_dump(mode="json"))
    await session.commit()
    return {"status": "reconciled"}


async def settle_model_usage(session, attempt_id, actor, usage, price, max_tokens):
    """流式与非流式共用用量约束、费率快照和原预算桶结算"""
    if usage is None or usage.total_tokens != usage.prompt_tokens + usage.completion_tokens or usage.completion_tokens > max_tokens:
        raise AppError(502, "invalid_model_usage", "用量不符合请求约束，已保留预占等待核对")
    cost = ((Decimal(usage.prompt_tokens) * Decimal(price["input_per_million"]) +
             Decimal(usage.completion_tokens) * Decimal(price["output_per_million"])) / Decimal(1000000))
    cost = cost.quantize(Decimal("0.000001"), rounding=ROUND_UP)
    row = (await session.execute(sa.select(usage_attempt).where(usage_attempt.c.id == attempt_id))).mappings().one()
    if cost > row["source_reserved_amount"]:
        raise AppError(502, "reservation_bound_exceeded", "估算成本超过自动冻结金额，需管理员核对厂商用量及费率")
    await settle(session, attempt_id, actor, cost, usage=usage)
    await session.commit()
    return row, converted_amount(cost, (row["price_snapshot"] or {}).get("exchange", {}).get("multiplier", "1"))


async def record_invocation_failure(session, request, attempt_id, actor, error, price, usage=None, *, undispatched=False):
    """保留不确定费用；仅流式确认未建立厂商连接时允许零费用释放预占"""
    with anyio.CancelScope(shield=True):
        await session.rollback()
        code = error.code if isinstance(error, AppError) else "invocation_interrupted"
        values = dict(error_code=code, **modification(actor))
        usage = usage or getattr(error, "usage", None)
        if price.get("routing"):
            values["price_snapshot"] = {**price, "routing": {**price["routing"],
                "provider_request_id": getattr(error, "provider_request_id", "")}}
        if usage is not None:
            values.update(prompt_tokens=usage.prompt_tokens, completion_tokens=usage.completion_tokens)
        result = await session.execute(usage_attempt.update().where(usage_attempt.c.id == attempt_id,
            usage_attempt.c.status == 1).values(**values))
        if result.rowcount and undispatched and code in {"model_not_dispatched", "model_endpoint_invalid"}:
            await settle(session, attempt_id, actor, Decimal(0))
        if result.rowcount and code == "reservation_bound_exceeded":
            await session.execute(price_rule.update().where(price_rule.c.id == int(price["id"]),
                price_rule.c.lock_version == price["version"]).values(status=0, **modification(actor)))
            await audit(session, request, actor, "invocation:price-suspended", int(price["id"]),
                        {"attempt_id": str(attempt_id), "reason": "reservation_bound_exceeded"})
        if result.rowcount and code == "model_auth_failed" and price.get("routing"):
            deployment = price["routing"]["actual_deployment"]
            await session.execute(model_provider.update().where(
                model_provider.c.id == int(deployment["provider_id"]),
                model_provider.c.lock_version == deployment["provider_version"], common_filter(model_provider),
            ).values(credential_status=2, checked_at=sa.func.utc_timestamp()))
            await audit(session, request, actor, "invocation:deployment-auth-failed", int(deployment["provider_id"]),
                        {"attempt_id": str(attempt_id), "reason": code})
        await session.commit()


class CompletionStreamResponse(StreamingResponse):
    """在断开或发送失败时关闭厂商流并独立记账，避免依赖请求会话的清理时机"""

    def __init__(self, request, actor, body, attempt_id, config, route, price):
        self.request = request
        self.actor = actor
        self.input = body
        self.attempt_id = attempt_id
        self.config = config
        self.route = route
        self.price = price
        self.usage = None
        self.started = False
        self.finalized = False
        self.created = int(time.time())
        super().__init__(self.events(), media_type="text/event-stream", headers={
            "Cache-Control": "no-store", "X-Accel-Buffering": "no", "X-BLM-Attempt-ID": str(attempt_id),
        })

    async def __call__(self, scope, receive, send):
        try:
            # 同时监听断开，客户端取消后不继续等待上游生成或超时
            async with anyio.create_task_group() as tasks:
                async def stream():
                    try:
                        await self.stream_response(send)
                    except OSError:
                        pass
                    finally:
                        tasks.cancel_scope.cancel()

                tasks.start_soon(stream)
                await self.listen_for_disconnect(receive)
                tasks.cancel_scope.cancel()
        finally:
            with anyio.CancelScope(shield=True):
                try:
                    await self.body_iterator.aclose()
                finally:
                    if not self.finalized:
                        code = "invocation_interrupted" if self.started else "model_not_dispatched"
                        await self.record_failure(AppError(499, code,
                            "客户端取消或连接中断，已保留预占等待核对"))

    def chunk(self, choices, usage=None):
        value = dict(id="chatcmpl-blm-" + str(self.attempt_id), object="chat.completion.chunk",
                     created=self.created, model=self.input.model, choices=choices)
        if self.input.stream_options and self.input.stream_options.include_usage:
            value["usage"] = usage.model_dump() if usage is not None else None
        return "data: " + json.dumps(value, ensure_ascii=False) + "\n\n"

    async def record_failure(self, error):
        with anyio.CancelScope(shield=True):
            async with self.request.app.state.storage.session_factory() as session:
                await record_invocation_failure(session, self.request, self.attempt_id, self.actor,
                                                error, self.price, self.usage, undispatched=True)
            self.finalized = True

    async def events(self):
        self.started = True
        try:
            text_seen = False
            async with aclosing(self.request.app.state.model_client.stream_messages(
                self.config, self.route["model_code"], provider_messages(self.input, self.route),
                self.input.max_tokens,
            )) as chunks:
                async for chunk in chunks:
                    if chunk.usage is not None:
                        self.usage = chunk.usage
                    if chunk.choices:
                        choice = chunk.choices[0]
                        text_seen = text_seen or bool(choice.delta.content)
                        yield self.chunk([dict(index=0, delta=choice.delta.model_dump(exclude_none=True),
                                               finish_reason=choice.finish_reason)])
            if not text_seen:
                raise AppError(502, "empty_model_response", "厂商未返回文本，已保留预占等待核对")
            with anyio.CancelScope(shield=True):
                async with self.request.app.state.storage.session_factory() as session:
                    await settle_model_usage(session, self.attempt_id, self.actor, self.usage,
                                             self.price, self.input.max_tokens)
                self.finalized = True
            if self.input.stream_options and self.input.stream_options.include_usage:
                yield self.chunk([], self.usage)
            yield "data: [DONE]\n\n"
        except Exception as error:
            await self.record_failure(error)
            code = error.code if isinstance(error, AppError) else "invocation_interrupted"
            message = "模型流未正常完成，请核对用量记录后再决定是否重试"
            yield "data: " + json.dumps({"error": {"code": code, "message": message},
                                         "attempt_id": str(self.attempt_id)}, ensure_ascii=False) + "\n\n"


def provider_messages(body, route) -> list[dict[str, str]]:
    """按授权路由版本前置模型系统提示词，保留客户端消息且不修改原请求"""
    if isinstance(body, CompatibleInput):
        return body.reservation_messages(route)
    messages = [item.model_dump() for item in body.messages]
    prompt = route.get("system_prompt")
    return [{"role": "system", "content": prompt}, *messages] if prompt else messages


def automatic_reservation(messages: list[dict[str, str]], max_tokens: int, price) -> Decimal:
    """以完整消息UTF-8字节数、消息开销及最大输出估算本次冻结，不依赖手工预占配置"""
    input_bound = len(json.dumps(messages, ensure_ascii=False).encode("utf-8")) + len(messages) * 64 + 256
    amount = (Decimal(input_bound) * Decimal(price["input_per_million"]) +
              Decimal(max_tokens) * Decimal(price["output_per_million"])) / Decimal(1000000)
    return amount.quantize(Decimal("0.000001"), rounding=ROUND_UP)
