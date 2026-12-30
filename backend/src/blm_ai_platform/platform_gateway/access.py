"""单级模型使用审批，决定、授权、预算规则及审计在平台本地事务内提交"""

import secrets
from datetime import UTC, datetime
from typing import Annotated, Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import SecretStr
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from blm_ai_platform.platform_gateway.access_models import (
    access_audit, company_budget, grant_budget, model_application, model_decision, model_grant, model_product, model_route,
)
from blm_ai_platform.platform_gateway.access_schemas import (
    ApplicationInput, BudgetInput, Currency, DecisionInput, ProductStatusInput, PublishInput,
    RevokeInput, VersionInput,
)
from blm_ai_platform.platform_gateway.admin import require_browser_principal, require_model_admin
from blm_ai_platform.platform_gateway.invocation_models import price_rule
from blm_ai_platform.platform_gateway.currency import load_currency
from blm_ai_platform.platform_gateway.models import model_provider, model_resource
from blm_ai_platform.shared.browser_auth import BrowserPrincipal, protect_browser_request, session_cookie_name
from blm_ai_platform.shared.context import get_request_context
from blm_ai_platform.shared.db.dependencies import get_db_session
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.db.schema import schema_revision_supported


router = APIRouter(prefix="/api/v1", tags=["model-access"], dependencies=[Depends(protect_browser_request)])
Employee = Annotated[BrowserPrincipal, Depends(require_browser_principal)]
Administrator = Annotated[BrowserPrincipal, Depends(require_model_admin)]
Page = Annotated[int, Query(ge=1, le=100000)]
PathId = Annotated[int, Path(gt=0, le=2**63 - 1)]
CURRENCIES = {"CNY": 1, "USD": 2}
APPLICATION_STATUSES = {1: "pending", 2: "approved", 3: "rejected", 4: "cancelled"}


async def access_database(request: Request, session: Annotated[AsyncSession, Depends(get_db_session)]):
    revision = await session.scalar(sa.text("SELECT version_num FROM alembic_version"))
    if not schema_revision_supported(revision,
        agent_definitions_enabled=request.app.state.settings.agent_definitions_enabled):
        raise AppError(503, "model_access_migration_required", "使用申请与审批数据库迁移尚未执行")
    try:
        yield session
    except IntegrityError:
        await session.rollback()
        raise AppError(409, "model_access_conflict", "记录已被并发处理或幂等键已使用，请刷新后重试") from None


Database = Annotated[AsyncSession, Depends(access_database)]


def now_utc() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None, microsecond=0)


def iso_date(value: datetime | None) -> str | None:
    return value.replace(tzinfo=UTC).isoformat() if value else None


def common_filter(table):
    return sa.and_(table.c.tenant_id == 0, table.c.is_deleted == 0)


def author(actor: BrowserPrincipal) -> dict:
    return dict(create_user_id=int(actor.id), create_user_name=actor.username,
                modify_user_id=int(actor.id), modify_user_name=actor.username)


def modification(actor: BrowserPrincipal) -> dict:
    return dict(modify_user_id=int(actor.id), modify_user_name=actor.username, modify_date=sa.func.utc_timestamp(),
                lock_version=sa.literal_column("lock_version") + 1)


async def audit(session: AsyncSession, request: Request, actor: BrowserPrincipal,
                action: str, target_id: int, details: dict) -> None:
    await session.execute(access_audit.insert().values(
        id=secrets.randbelow(2**63 - 1) + 1, action=action, target_id=target_id, details=details,
        request_id=get_request_context(request).request_id, **author(actor),
    ))


async def lock_product(session: AsyncSession, product_id: int, *, include_deleted: bool = False):
    row = (await session.execute(sa.select(model_product).where(
        model_product.c.tenant_id == 0 if include_deleted else common_filter(model_product),
        model_product.c.id == product_id,
    ).with_for_update())).mappings().one_or_none()
    if row is None:
        raise AppError(404, "model_product_missing", "逻辑模型不存在")
    return row


async def resource_snapshot(session: AsyncSession, resource_id: int, *, locked: bool = False):
    statement = sa.select(
        model_resource.c.id, model_resource.c.provider_id, model_resource.c.model_code,
        model_resource.c.status, model_provider.c.status.label("provider_status"),
        model_provider.c.code.label("provider_code"), model_provider.c.base_url,
    ).select_from(model_resource.join(model_provider, model_resource.c.provider_id == model_provider.c.id)).where(
        common_filter(model_resource), common_filter(model_provider), model_resource.c.id == resource_id,
    )
    row = (await session.execute(statement.with_for_update() if locked else statement)).mappings().one_or_none()
    if row is None or row["status"] != 1 or row["provider_status"] != 1:
        raise AppError(409, "model_deployment_unavailable", "模型资源或厂商已停用，不能发布或批准")
    return row


async def available_route(session: AsyncSession, product, route_id: int):
    if product["status"] != 1 or product["published_route_id"] != route_id:
        raise AppError(409, "model_publication_changed", "模型已停用或发布版本已变化，请撤回旧申请并重新申请")
    route = (await session.execute(sa.select(model_route).where(
        common_filter(model_route), model_route.c.id == route_id, model_route.c.product_id == product["id"],
    ))).mappings().one_or_none()
    if route is None:
        raise AppError(409, "model_route_missing", "发布版本不可用")
    resource = await resource_snapshot(session, route["resource_id"], locked=True)
    if any(route[key] != resource[key] for key in ("provider_id", "provider_code", "model_code", "base_url")):
        raise AppError(409, "model_deployment_changed", "数据发送部署已变化，须重新发布并申请")
    return route


def route_view(route, *, include_system_prompt=False) -> dict:
    return dict(id=str(route["id"]), version=route["version"], resource_id=str(route["resource_id"]),
                provider=route["provider_code"], model=route["model_code"], destination=route["base_url"],
                data_policy=route["data_policy"], fallback=(
                    f'{route["fallback_snapshot"]["provider_code"]} / {route["fallback_snapshot"]["model_code"]}'
                    if route.get("fallback_snapshot") else "无备用部署，不自动降级"),
                fallback_snapshot=({**route["fallback_snapshot"], **{
                    key: str(route["fallback_snapshot"][key]) for key in ("id", "resource_id", "provider_id")
                }} if route.get("fallback_snapshot") else None),
                **({"system_prompt": route.get("system_prompt") or ""} if include_system_prompt else {}))


async def resource_map(session: AsyncSession, ids) -> dict:
    if not ids:
        return {}
    rows = (await session.execute(sa.select(
        model_resource.c.id, model_resource.c.status, model_resource.c.model_code, model_resource.c.provider_id,
        model_provider.c.status.label("provider_status"), model_provider.c.code.label("provider_code"), model_provider.c.base_url,
    ).select_from(model_resource.join(model_provider, model_resource.c.provider_id == model_provider.c.id)).where(
        common_filter(model_resource), common_filter(model_provider), model_resource.c.id.in_(ids),
    ))).mappings().all()
    return {row["id"]: row for row in rows}


def route_matches(route, resource) -> bool:
    return bool(route and resource and resource["status"] == 1 and resource["provider_status"] == 1 and all(
        route[key] == resource[key] for key in ("provider_id", "provider_code", "model_code", "base_url")))


async def product_page(session: AsyncSession, page: int, *, admin: bool, name: str = "") -> dict:
    where = [common_filter(model_product)]
    if name.strip():
        where.append(sa.func.lower(model_product.c.name).contains(name.strip().lower(), autoescape=True))
    if not admin:
        where.append(model_product.c.status == 1)
    total = await session.scalar(sa.select(sa.func.count()).select_from(model_product).where(*where))
    products = (await session.execute(sa.select(model_product).where(*where)
        .order_by(model_product.c.create_date.desc(), model_product.c.id.desc()).offset((page - 1) * 20).limit(20))).mappings().all()
    route_ids = [item["published_route_id"] for item in products]
    routes = (await session.execute(sa.select(model_route).where(
        common_filter(model_route), model_route.c.id.in_(route_ids),
    ))).mappings().all() if route_ids else []
    route_by_id = {item["id"]: item for item in routes}
    prices = (await session.execute(sa.select(price_rule).where(
        common_filter(price_rule), price_rule.c.route_id.in_(route_ids),
    ))).mappings().all() if admin and route_ids else []
    price_by_route = {item["route_id"]: dict(
        currency={1: "CNY", 2: "USD"}[item["currency"]], input_per_million=str(item["input_per_million"]),
        output_per_million=str(item["output_per_million"]), max_output_tokens=item["max_output_tokens"],
        source=item["source"], status=item["status"], version=item["lock_version"],
    ) for item in prices}

    resource_ids = [item["resource_id"] for item in routes]
    resource_by_id = await resource_map(session, resource_ids)
    items = []
    for product in products:
        route = route_by_id.get(product["published_route_id"])
        resource = resource_by_id.get(route["resource_id"]) if route else None
        available = product["status"] == 1 and route_matches(route, resource)
        items.append(dict(id=str(product["id"]), code=product["code"], name=product["name"], status=product["status"],
                          version=product["lock_version"], available=available, route=route_view(route, include_system_prompt=admin) if route else None,
                          **({"price": price_by_route.get(product["published_route_id"])} if admin else {})))
    return dict(items=items, total=total, page=page, page_size=20)


@router.get("/model-catalog", summary="员工查看已发布逻辑模型及数据发送范围")
async def catalog(actor: Employee, session: Database, page: Page = 1, name: Annotated[str, Query(max_length=100)] = "") -> dict:
    result = await product_page(session, page, admin=False, name=name)
    if actor.admin or not result["items"]:
        return result
    latest_application = sa.select(model_application.c.id).where(common_filter(model_application),
        model_application.c.applicant_id == int(actor.id), model_application.c.product_id == model_product.c.id
    ).order_by(model_application.c.create_date.desc(), model_application.c.id.desc()).limit(1).correlate(model_product).scalar_subquery()
    latest_grant = sa.select(model_grant.c.id).where(common_filter(model_grant),
        model_grant.c.user_id == int(actor.id), model_grant.c.product_id == model_product.c.id
    ).order_by(model_grant.c.create_date.desc(), model_grant.c.id.desc()).limit(1).correlate(model_product).scalar_subquery()
    rows = (await session.execute(sa.select(model_product.c.id,
        model_application.c.status.label("application_status"), model_grant.c.status.label("grant_status"),
        model_grant.c.valid_until, model_grant.c.route_id, grant_budget.c.monthly_limit, grant_budget.c.currency
    ).select_from(model_product.outerjoin(model_application, model_application.c.id == latest_application)
        .outerjoin(model_grant, model_grant.c.id == latest_grant)
        .outerjoin(grant_budget, (grant_budget.c.grant_id == model_grant.c.id) & common_filter(grant_budget)))
        .where(common_filter(model_product), model_product.c.id.in_([int(item["id"]) for item in result["items"]])))).mappings().all()
    by_product = {str(row["id"]): row for row in rows}
    for item in result["items"]:
        row = by_product[item["id"]]
        grant_status = None
        if row["grant_status"] is not None:
            grant_status = "revoked" if row["grant_status"] == 2 else "expired" if row["valid_until"] <= now_utc() else "active"
        item["access"] = dict(application_status=APPLICATION_STATUSES.get(row["application_status"]),
            grant_status=grant_status, monthly_budget=str(row["monthly_limit"]) if row["monthly_limit"] is not None else None,
            currency={1: "CNY", 2: "USD"}.get(row["currency"]), valid_until=iso_date(row["valid_until"]),
            current_version=bool(item["route"] and str(row["route_id"]) == item["route"]["id"]))
    return result


@router.get("/admin/model-products", summary="平台管理员分页查看逻辑模型及发布版本")
async def products(actor: Administrator, session: Database, page: Page = 1, name: Annotated[str, Query(max_length=100)] = "") -> dict:
    return await product_page(session, page, admin=True, name=name)


@router.get("/admin/model-deployments", summary="读取可用于发布的已登记资源元数据，不返回厂商凭据")
async def deployments(actor: Administrator, session: Database) -> list[dict]:
    rows = (await session.execute(sa.select(
        model_resource.c.id, model_resource.c.name, model_resource.c.model_code, model_provider.c.code.label("provider"),
    ).select_from(model_resource.join(model_provider, model_resource.c.provider_id == model_provider.c.id)).where(
        common_filter(model_resource), common_filter(model_provider), model_resource.c.status == 1, model_provider.c.status == 1,
    ).order_by(model_provider.c.code, model_resource.c.model_code).limit(100))).mappings().all()
    return [dict(id=str(row["id"]), name=row["name"], model=row["model_code"], provider=row["provider"]) for row in rows]


@router.post("/admin/model-products/publish", summary="发布不可变主备部署及费率版本，不自动授予使用权")
async def publish(body: PublishInput, actor: Administrator, session: Database, request: Request) -> dict:
    product = (await session.execute(sa.select(model_product).where(
        model_product.c.tenant_id == 0, model_product.c.code == body.code,
    ).with_for_update())).mappings().one_or_none()
    if product and product["is_deleted"]:
        raise AppError(409, "model_product_deleted", "该编码的逻辑模型已删除，请使用新编码发布")
    if (product is None and body.version != 0) or (product and product["lock_version"] != body.version):
        raise AppError(409, "model_product_changed", "逻辑模型已变化，请刷新后发布")
    product_id = product["id"] if product else secrets.randbelow(2**63 - 1) + 1
    if product is None:
        await session.execute(model_product.insert().values(id=product_id, code=body.code, name=body.name, **author(actor)))
    source = await resource_snapshot(session, body.resource_id, locked=True)
    fallback = None
    if body.fallback:
        backup = await resource_snapshot(session, body.fallback.resource_id, locked=True)
        fallback = {**dict(backup), "resource_id": backup["id"],
                    "price": body.fallback.price.model_dump(mode="json")}
    version = (await session.scalar(sa.select(sa.func.max(model_route.c.version)).where(
        common_filter(model_route), model_route.c.product_id == product_id,
    )) or 0) + 1
    route_id = secrets.randbelow(2**63 - 1) + 1
    await session.execute(model_route.insert().values(
        id=route_id, product_id=product_id, version=version, resource_id=source["id"],
        provider_id=source["provider_id"], provider_code=source["provider_code"], model_code=source["model_code"],
        base_url=source["base_url"], data_policy=body.data_policy, system_prompt=body.system_prompt,
        fallback_snapshot=fallback, **author(actor),
    ))
    await session.execute(model_product.update().where(model_product.c.id == product_id).values(
        name=body.name, published_route_id=route_id, status=1, **modification(actor),
    ))
    if body.price is not None:
        price_id = secrets.randbelow(2**63 - 1) + 1
        await session.execute(price_rule.insert().values(
            id=price_id, route_id=route_id, currency=CURRENCIES[body.price.currency],
            input_per_million=body.price.input_per_million, output_per_million=body.price.output_per_million,
            max_output_tokens=body.price.max_output_tokens, source=body.price.source,
            reserve_per_call=0, status=1, **author(actor),
        ))
        await audit(session, request, actor, "invocation:price", price_id, body.price.model_dump(mode="json"))
    await audit(session, request, actor, "model:publish", product_id, dict(route_id=str(route_id), version=version))
    await session.commit()
    return dict(id=str(product_id), route_id=str(route_id), route_version=version)


@router.put("/admin/model-products/{product_id}/status", summary="停用逻辑模型立即覆盖历史授权的可用状态")
async def product_status(product_id: PathId, body: ProductStatusInput, actor: Administrator,
                         session: Database, request: Request) -> dict:
    product = await lock_product(session, product_id)
    if product["lock_version"] != body.version:
        raise AppError(409, "model_product_changed", "逻辑模型已变化，请刷新")
    if body.status == 1:
        await available_route(session, {**product, "status": 1}, product["published_route_id"])
    await session.execute(model_product.update().where(model_product.c.id == product_id).values(
        status=body.status, **modification(actor),
    ))
    await audit(session, request, actor, "model:status", product_id, dict(status=body.status))
    await session.commit()
    return dict(id=str(product_id), status=body.status)


@router.get("/admin/company-model-budgets", summary="读取公司共享月度金额规则，未配置不表示无限预算")
async def budgets(actor: Administrator, session: Database) -> list[dict]:
    rows = (await session.execute(sa.select(company_budget).where(common_filter(company_budget)))).mappings().all()
    return [dict(currency={1: "CNY", 2: "USD"}[row["currency"]], monthly_limit=str(row["monthly_limit"]),
                 status=row["status"], version=row["lock_version"]) for row in rows]


@router.put("/admin/company-model-budgets/{currency}", summary="显式设置公司月度共享上限，审批不会自动提高该上限")
async def save_budget(currency: Currency, body: BudgetInput, actor: Administrator,
                      session: Database, request: Request) -> dict:
    from sqlalchemy.dialects.mysql import insert

    code = CURRENCIES[currency]
    policy = await load_currency(session, locked=True)
    if code != policy["currency"]:
        raise AppError(422, "budget_currency_mismatch", "公司预算必须使用统一预算币种")
    await session.execute(insert(company_budget).values(id=code, currency=code, **author(actor))
                          .on_duplicate_key_update(id=company_budget.c.id))
    row = (await session.execute(sa.select(company_budget).where(
        common_filter(company_budget), company_budget.c.currency == code,
    ).with_for_update())).mappings().one()
    if row["lock_version"] != body.version:
        raise AppError(409, "company_budget_changed", "公司预算已变化，请刷新")
    await session.execute(company_budget.update().where(company_budget.c.id == row["id"]).values(
        monthly_limit=body.monthly_limit, status=body.status, **modification(actor),
    ))
    await audit(session, request, actor, "budget:update", row["id"], dict(
        currency=currency, monthly_limit=str(body.monthly_limit), status=body.status, reason=body.reason,
    ))
    await session.commit()
    return dict(currency=currency, monthly_limit=str(body.monthly_limit), status=body.status, version=body.version + 1)


def application_view(row, product, route, decision) -> dict:
    return dict(
        id=str(row["id"]), applicant_id=str(row["applicant_id"]), applicant_name=row["applicant_name"],
        department_id=str(row["department_id"]), product_id=str(row["product_id"]), product_code=product["code"],
        product_name=product["name"], route=route_view(route), requested_monthly_budget=str(row["requested_monthly_budget"]),
        currency={1: "CNY", 2: "USD"}[row["currency"]], reason=row["reason"], estimated_usage=row["estimated_usage"],
        valid_until=iso_date(row["valid_until"]), status=APPLICATION_STATUSES[row["status"]],
        version=row["lock_version"], created_at=iso_date(row["create_date"]),
        decision=dict(reason=decision["reason"], actor=decision["create_user_name"],
                      created_at=iso_date(decision["create_date"]), **{
                          key: decision["payload"].get(key) for key in ("approved_monthly_budget", "valid_until")
                      }) if decision else None,
    )


async def application_views(session: AsyncSession, rows) -> list[dict]:
    if not rows:
        return []
    products = (await session.execute(sa.select(model_product).where(
        model_product.c.tenant_id == 0, model_product.c.id.in_({row["product_id"] for row in rows}),
    ))).mappings().all()
    routes = (await session.execute(sa.select(model_route).where(
        common_filter(model_route), model_route.c.id.in_({row["route_id"] for row in rows}),
    ))).mappings().all()
    decisions = (await session.execute(sa.select(model_decision).where(
        common_filter(model_decision), model_decision.c.application_id.in_([row["id"] for row in rows]),
    ))).mappings().all()
    product_by_id = {row["id"]: row for row in products}
    route_by_id = {row["id"]: row for row in routes}
    decision_by_application = {row["application_id"]: row for row in decisions}
    return [application_view(row, product_by_id[row["product_id"]], route_by_id[row["route_id"]],
                             decision_by_application.get(row["id"])) for row in rows]


@router.post("/model-applications", summary="当前员工提交使用申请，同模型只允许一个待审批申请")
async def apply(body: ApplicationInput, actor: Employee, session: Database, request: Request) -> dict:
    product = await lock_product(session, body.product_id)
    previous = (await session.execute(sa.select(model_application).where(
        common_filter(model_application), model_application.c.applicant_id == int(actor.id),
        model_application.c.request_key == str(body.request_key),
    ).with_for_update())).mappings().one_or_none()
    until = body.valid_until.replace(tzinfo=None)
    if previous:
        expected = dict(product_id=body.product_id, route_id=body.route_id,
                        requested_monthly_budget=body.requested_monthly_budget, currency=CURRENCIES[body.currency],
                        valid_until=until, reason=body.reason, estimated_usage=body.estimated_usage)
        if any(previous[key] != value for key, value in expected.items()):
            raise AppError(409, "application_key_reused", "提交幂等键已用于不同内容")
        return (await application_views(session, [previous]))[0]
    if until <= now_utc():
        raise AppError(422, "invalid_valid_until", "申请有效期必须晚于当前时间")
    policy = await load_currency(session, locked=True)
    if CURRENCIES[body.currency] != policy["currency"]:
        raise AppError(422, "budget_currency_mismatch", "模型申请必须使用统一预算币种")
    await available_route(session, product, body.route_id)
    pending = await session.scalar(sa.select(model_application.c.id).where(
        common_filter(model_application), model_application.c.applicant_id == int(actor.id),
        model_application.c.product_id == body.product_id, model_application.c.status == 1,
    ).with_for_update())
    if pending:
        raise AppError(409, "model_application_pending", "该模型已有待审批申请，请勿重复提交")
    application_id = secrets.randbelow(2**63 - 1) + 1
    await session.execute(model_application.insert().values(
        id=application_id, applicant_id=int(actor.id), applicant_name=actor.display_name,
        department_id=int(actor.department_id), product_id=body.product_id, route_id=body.route_id,
        requested_monthly_budget=body.requested_monthly_budget, currency=CURRENCIES[body.currency],
        valid_until=until, reason=body.reason, estimated_usage=body.estimated_usage,
        request_key=str(body.request_key), **author(actor),
    ))
    await audit(session, request, actor, "application:submit", application_id, dict(product_id=str(body.product_id)))
    await session.commit()
    row = (await session.execute(sa.select(model_application).where(model_application.c.id == application_id))).mappings().one()
    return (await application_views(session, [row]))[0]


async def application_page(session: AsyncSession, actor: BrowserPrincipal, page: int, status: str, *, admin: bool, model_code: str = "") -> dict:
    conditions = [common_filter(model_application)]
    if not admin:
        conditions.append(model_application.c.applicant_id == int(actor.id))
    elif not actor.admin:
        conditions.append(sa.or_(model_application.c.applicant_id.in_(actor.management_user_ids),
            model_application.c.department_id.in_(actor.management_department_ids)))
    if status:
        conditions.append(model_application.c.status == {v: k for k, v in APPLICATION_STATUSES.items()}[status])
    if model_code.strip():
        conditions.append(model_application.c.product_id.in_(sa.select(model_product.c.id).where(
            model_product.c.tenant_id == 0, model_product.c.code.startswith(model_code.strip(), autoescape=True))))
    total = await session.scalar(sa.select(sa.func.count()).select_from(model_application).where(*conditions))
    rows = (await session.execute(sa.select(model_application).where(*conditions)
        .order_by(model_application.c.create_date.desc(), model_application.c.id.desc())
        .offset((page - 1) * 20).limit(20))).mappings().all()
    items = await application_views(session, rows)
    if admin and rows:
        grant_conditions = [*grant_scope(actor, admin=True), model_grant.c.application_id.in_([row["id"] for row in rows])]
        grants = (await session.execute(grant_rows(grant_conditions))).mappings().all()
        by_application = {grant["application_id"]: grant for grant in await grant_views(session, grants)}
        for item in items:
            item["grant"] = by_application.get(item["id"])
    return dict(items=items, total=total, page=page, page_size=20)


@router.get("/model-applications", summary="仅查看本人申请，部门负责人不默认获得他人申请正文")
async def my_applications(actor: Employee, session: Database, page: Page = 1,
                          status: Literal["", "pending", "approved", "rejected", "cancelled"] = "",
                          model_code: Annotated[str, Query(max_length=64)] = "") -> dict:
    return await application_page(session, actor, page, status, admin=False, model_code=model_code)


@router.get("/admin/model-applications", summary="平台管理员分页处理公司员工的单级申请")
async def approval_queue(actor: Administrator, session: Database, page: Page = 1,
                         status: Literal["", "pending", "approved", "rejected", "cancelled"] = "pending",
                         model_code: Annotated[str, Query(max_length=64)] = "") -> dict:
    return await application_page(session, actor, page, status, admin=True, model_code=model_code)


async def lock_application(session: AsyncSession, application_id: int, actor: BrowserPrincipal, *, admin: bool):
    conditions = [common_filter(model_application), model_application.c.id == application_id]
    if not admin:
        conditions.append(model_application.c.applicant_id == int(actor.id))
    elif not actor.admin:
        conditions.append(sa.or_(model_application.c.applicant_id.in_(actor.management_user_ids),
            model_application.c.department_id.in_(actor.management_department_ids)))
    reference = (await session.execute(sa.select(model_application.c.product_id).where(*conditions))).mappings().one_or_none()
    if reference is None:
        raise AppError(404, "model_application_missing", "申请不存在或无权访问")
    # 定位只读事务先结束，避免锁等待后仍从旧一致性快照读取幂等审批决定
    await session.rollback()
    product = await lock_product(session, reference["product_id"], include_deleted=True)
    row = (await session.execute(sa.select(model_application).where(*conditions).with_for_update())).mappings().one()
    return product, row


@router.post("/model-applications/{application_id}/cancel", summary="本人撤回待审批申请，不撤销已有授权")
async def cancel_application(application_id: PathId, body: VersionInput, actor: Employee,
                             session: Database, request: Request) -> dict:
    _, row = await lock_application(session, application_id, actor, admin=False)
    if row["status"] != 1 or row["lock_version"] != body.version:
        raise AppError(409, "application_not_pending", "申请已被处理，请刷新")
    await session.execute(model_application.update().where(model_application.c.id == application_id).values(
        status=4, pending_slot=application_id, **modification(actor),
    ))
    await audit(session, request, actor, "application:cancel", application_id, {})
    await session.commit()
    return dict(id=str(application_id), status="cancelled")


@router.post("/admin/model-applications/{application_id}/decisions", summary="禁止自批；批准时原子保存决定、授权、个人预算和审计")
async def decide(application_id: PathId, body: DecisionInput, actor: Administrator,
                  session: Database, request: Request) -> dict:
    product, row = await lock_application(session, application_id, actor, admin=True)
    cookie=request.cookies.get(session_cookie_name(request.app.state.settings.environment),"")
    await request.app.state.internal_client.get_browser_principal(SecretStr(cookie),row["applicant_id"])
    if row["applicant_id"] == int(actor.id):
        raise AppError(403, "self_approval_forbidden", "不能审批本人申请，请由另一位平台管理员处理")
    previous = (await session.execute(sa.select(model_decision).where(
        common_filter(model_decision), model_decision.c.create_user_id == int(actor.id),
        model_decision.c.request_key == str(body.request_key),
    ))).mappings().one_or_none()
    payload = body.model_dump(mode="json")
    if previous:
        if previous["application_id"] != application_id or previous["payload"] != payload:
            raise AppError(409, "decision_key_reused", "审批幂等键已用于不同内容")
        return (await application_views(session, [row]))[0]
    if row["status"] != 1 or row["lock_version"] != body.version:
        raise AppError(409, "application_not_pending", "申请已被处理，请刷新")
    now = now_utc()
    if body.decision == "approve":
        until = body.valid_until.replace(tzinfo=None)
        if until <= now or until > row["valid_until"] or body.approved_monthly_budget > row["requested_monthly_budget"]:
            raise AppError(422, "approval_terms_exceeded", "批准金额和期限不能超过申请范围，期限必须有效")
        cookie = request.cookies.get(session_cookie_name(request.app.state.settings.environment), "")
        await request.app.state.internal_client.get_browser_principal(SecretStr(cookie), row["applicant_id"])
        await available_route(session, product, row["route_id"])
        parent = (await session.execute(sa.select(company_budget).where(
            common_filter(company_budget), company_budget.c.currency == row["currency"],
        ).with_for_update())).mappings().one_or_none()
        if parent is None or parent["status"] != 1 or parent["monthly_limit"] < body.approved_monthly_budget:
            raise AppError(409, "company_budget_required", "公司同币种月度预算未配置、已停用或低于本次批准金额")
        old_ids = list((await session.scalars(sa.select(model_grant.c.id).where(
            common_filter(model_grant), model_grant.c.user_id == row["applicant_id"],
            model_grant.c.product_id == row["product_id"], model_grant.c.status == 1,
        ).with_for_update())).all())
        if old_ids:
            await session.execute(model_grant.update().where(model_grant.c.id.in_(old_ids)).values(
                status=2, revoke_reason="新批准授权替换旧版本", **modification(actor),
            ))
        grant_id = secrets.randbelow(2**63 - 1) + 1
        await session.execute(model_grant.insert().values(
            id=grant_id, application_id=application_id, user_id=row["applicant_id"], product_id=row["product_id"],
            route_id=row["route_id"], valid_from=now, valid_until=until, status=1, **author(actor),
        ))
        await session.execute(grant_budget.insert().values(
            id=secrets.randbelow(2**63 - 1) + 1, grant_id=grant_id, currency=row["currency"],
            monthly_limit=body.approved_monthly_budget, **author(actor),
        ))
    state = 2 if body.decision == "approve" else 3
    await session.execute(model_decision.insert().values(
        id=secrets.randbelow(2**63 - 1) + 1, application_id=application_id, decision=state,
        request_key=str(body.request_key), payload=payload, reason=body.reason, **author(actor),
    ))
    await session.execute(model_application.update().where(model_application.c.id == application_id).values(
        status=state, pending_slot=application_id, **modification(actor),
    ))
    await audit(session, request, actor, "application:" + body.decision, application_id,
                dict(grant_id=str(grant_id) if state == 2 else None,
                     replaced_grant_ids=[str(value) for value in old_ids] if state == 2 else []))
    await session.commit()
    updated = (await session.execute(sa.select(model_application).where(model_application.c.id == application_id))).mappings().one()
    return (await application_views(session, [updated]))[0]


def grant_scope(actor: BrowserPrincipal, *, admin: bool):
    conditions = [common_filter(model_grant)]
    if not admin:
        conditions.append(model_grant.c.user_id == int(actor.id))
    elif not actor.admin:
        conditions.append(model_grant.c.user_id.in_(actor.management_user_ids))
    return conditions


def grant_rows(conditions):
    return (sa.select(model_grant, grant_budget.c.currency, grant_budget.c.monthly_limit, model_application.c.applicant_name)
        .select_from(model_grant.join(grant_budget, model_grant.c.id == grant_budget.c.grant_id)
                     .join(model_application, model_grant.c.application_id == model_application.c.id))
        .where(*conditions, common_filter(grant_budget), common_filter(model_application)))


async def grant_page(actor: BrowserPrincipal, session: AsyncSession, page: int, *, admin: bool) -> dict:
    conditions = grant_scope(actor, admin=admin)
    total = await session.scalar(sa.select(sa.func.count()).select_from(model_grant).where(*conditions))
    rows = (await session.execute(grant_rows(conditions)
        .order_by(model_grant.c.create_date.desc(), model_grant.c.id.desc())
        .offset((page - 1) * 20).limit(20))).mappings().all()
    return dict(items=await grant_views(session, rows), total=total, page=page, page_size=20)


async def grant_views(session: AsyncSession, rows) -> list[dict]:
    if not rows:
        return []
    products = (await session.execute(sa.select(model_product).where(
        model_product.c.tenant_id == 0, model_product.c.id.in_({row["product_id"] for row in rows}),
    ))).mappings().all()
    routes = (await session.execute(sa.select(model_route).where(
        common_filter(model_route), model_route.c.id.in_({row["route_id"] for row in rows}),
    ))).mappings().all()
    parents = (await session.execute(sa.select(company_budget).where(
        common_filter(company_budget), company_budget.c.currency.in_({row["currency"] for row in rows}),
    ))).mappings().all()
    product_by_id = {row["id"]: row for row in products}
    route_by_id = {row["id"]: row for row in routes}
    parent_by_currency = {row["currency"]: row for row in parents}
    sources = await resource_map(session, {row["resource_id"] for row in routes})
    items = []
    for row in rows:
        product = product_by_id[row["product_id"]]
        route = route_by_id[row["route_id"]]
        parent = parent_by_currency.get(row["currency"])
        status = "active"
        if row["status"] == 2:
            status = "revoked"
        elif row["valid_until"] <= now_utc():
            status = "expired"
        elif (product["status"] != 1 or parent is None or parent["status"] != 1 or parent["monthly_limit"] <= 0
              or not route_matches(route, sources.get(route["resource_id"]))):
            status = "suspended"
        items.append(dict(id=str(row["id"]), application_id=str(row["application_id"]), user_id=str(row["user_id"]),
            applicant_name=row["applicant_name"], product_name=product["name"],
            product_code=product["code"], route=route_view(route), status=status, version=row["lock_version"],
            monthly_budget=str(row["monthly_limit"]), currency={1: "CNY", 2: "USD"}[row["currency"]],
            effective_monthly_cap=str(min(parent["monthly_limit"], row["monthly_limit"])) if status == "active" else "0",
            valid_from=iso_date(row["valid_from"]), valid_until=iso_date(row["valid_until"]),
            revoke_reason=row["revoke_reason"], invocation_available=status == "active"))
    return items


@router.get("/model-grants", summary="本人授权与批准预算；有效资格仍需Key、费率及四层预算才能调用")
async def my_grants(actor: Employee, session: Database, page: Page = 1) -> dict:
    return await grant_page(actor, session, page, admin=False)


@router.get("/admin/model-grants", summary="平台管理员分页查询公司授权，撤销不覆盖审批事实")
async def company_grants(actor: Administrator, session: Database, page: Page = 1) -> dict:
    return await grant_page(actor, session, page, admin=True)


@router.post("/admin/model-grants/{grant_id}/revoke", summary="平台管理员撤销使用授权，不修改过去的批准事实")
async def revoke_grant(grant_id: PathId, body: RevokeInput, actor: Administrator,
                        session: Database, request: Request) -> dict:
    reference = (await session.execute(sa.select(model_grant.c.product_id).where(
        common_filter(model_grant), model_grant.c.id == grant_id,
    ))).mappings().one_or_none()
    if reference is None:
        raise AppError(404, "model_grant_missing", "授权不存在")
    await lock_product(session, reference["product_id"], include_deleted=True)
    row = (await session.execute(sa.select(model_grant).where(
        common_filter(model_grant), model_grant.c.id == grant_id,
    ).with_for_update())).mappings().one()
    cookie=request.cookies.get(session_cookie_name(request.app.state.settings.environment),"")
    await request.app.state.internal_client.get_browser_principal(SecretStr(cookie),row["user_id"])
    if row["status"] != 1 or row["lock_version"] != body.version:
        raise AppError(409, "model_grant_changed", "授权已变化，请刷新")
    await session.execute(model_grant.update().where(model_grant.c.id == grant_id).values(
        status=2, revoke_reason=body.reason, **modification(actor),
    ))
    await audit(session, request, actor, "grant:revoke", grant_id, dict(reason=body.reason))
    await session.commit()
    return dict(id=str(grant_id), status="revoked")


@router.delete("/admin/model-products/{product_id}", summary="管理员逻辑删除模型，保留历史授权、路由与调用账本")
async def delete_product(product_id: PathId, version: Annotated[int, Query(ge=0)],
                         actor: Administrator, session: Database, request: Request) -> dict:
    product = await lock_product(session, product_id)
    if product["lock_version"] != version:
        raise AppError(409, "model_product_changed", "逻辑模型已变化，请刷新后删除")
    await session.execute(model_product.update().where(model_product.c.id == product_id).values(
        status=0, is_deleted=1, delete_user_id=int(actor.id), delete_user_name=actor.username,
        delete_date=now_utc(), **modification(actor),
    ))
    await audit(session, request, actor, "model:delete", product_id, dict(code=product["code"]))
    await session.commit()
    return dict(id=str(product_id), status="deleted")
