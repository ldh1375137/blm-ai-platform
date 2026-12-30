"""按角色筛选逻辑模型，维护发布版本、费率与公司预算"""

import secrets
from datetime import UTC, datetime
from typing import Annotated

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Path, Query, Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from blm_ai_platform.platform_gateway.access_models import (
    access_audit, company_budget, model_product, model_route,
)
from blm_ai_platform.platform_gateway.access_schemas import (
    BudgetInput, Currency, ProductStatusInput, PublishInput,
)
from blm_ai_platform.platform_gateway.admin import require_browser_principal, require_model_admin
from blm_ai_platform.platform_gateway.invocation_models import price_rule
from blm_ai_platform.platform_gateway.currency import load_currency
from blm_ai_platform.platform_gateway.models import model_provider, model_resource
from blm_ai_platform.shared.browser_auth import BrowserPrincipal, protect_browser_request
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


async def product_page(session: AsyncSession, page: int, *, admin: bool, name: str = "", allowed_ids=None) -> dict:
    where = [common_filter(model_product)]
    if allowed_ids is not None:
        where.append(model_product.c.id.in_(allowed_ids))
    if name.strip():
        where.append(sa.func.lower(model_product.c.name).contains(name.strip().lower(), autoescape=True))
    if not admin:
        where.append(model_product.c.status == 1)
    total = await session.scalar(sa.select(sa.func.count()).select_from(model_product).where(*where))
    products = (await session.execute(sa.select(model_product).where(*where)
        .order_by(model_product.c.create_date.desc(), model_product.c.id.desc()).offset((page - 1) * 10).limit(10))).mappings().all()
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
    return dict(items=items, total=total, page=page, page_size=10)


@router.get("/model-catalog", summary="员工查看已发布逻辑模型及数据发送范围")
async def catalog(actor: Employee, session: Database, page: Page = 1, name: Annotated[str, Query(max_length=100)] = "") -> dict:
    ids = None if actor.admin else [int(r["resource_id"]) for r in actor.resource_access
        if r["resource_type"] == "model" and r["action"] == "invoke" and r["environment"] == actor.environment]
    return await product_page(session, page, admin=False, name=name, allowed_ids=ids)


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
