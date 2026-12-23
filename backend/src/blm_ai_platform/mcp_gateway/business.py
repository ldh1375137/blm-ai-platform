"""独立MCP服务绑定业务用户并实时继承业务数据范围，业务库始终只读"""

from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator
import sqlalchemy as sa

from blm_ai_platform.mcp_gateway.models import business_scope
from blm_ai_platform.mcp_gateway.routes import Actor, Database, PathId, administrator, audit_action
from blm_ai_platform.mcp_gateway.wms_database import account_page, account_summaries, resource_page, source_settings, user_scope
from blm_ai_platform.platform_gateway.access import author, common_filter, modification
from blm_ai_platform.shared.browser_auth import session_cookie_name
from blm_ai_platform.shared.errors import AppError

router = APIRouter(prefix="/internal/v1/mcp/business", tags=["mcp-business-permissions"])
ResourceId = Annotated[str, Field(pattern=r"^[1-9][0-9]{0,18}$", max_length=19)]


class BusinessBinding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: ResourceId

    @model_validator(mode="after")
    def check_ids(self):
        if int(self.id) >= 2**63:
            raise ValueError("业务账号ID超出范围")
        return self


class ScopeInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    version: int = Field(ge=0)
    source_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    binding: BusinessBinding | None
    confirmed: Literal[True]


async def target_principal(request, user_id):
    cookie = request.cookies.get(session_cookie_name(request.app.state.settings.environment), "")
    target = await request.app.state.internal_client.get_mcp_principal(SecretStr(cookie), user_id)
    if target.id != str(user_id):
        raise AppError(503, "business_identity_mismatch", "业务绑定目标身份复核失败")
    return target


def stored_binding(row):
    if not row or not row["business_user_id"]:
        return None
    return dict(id=str(row["business_user_id"]))


async def effective_scope(db, settings, actor, resolve=True):
    """中台管理员不获得业务权限特权，权限失效保留绑定身份以便管理员处理"""
    _, digest = source_settings(settings)
    row = (await db.execute(sa.select(business_scope).where(common_filter(business_scope),
        business_scope.c.id == int(actor.id)))).mappings().one_or_none()
    await db.rollback()
    changed = bool(row and row["source_digest"] != digest)
    binding = stored_binding(row)
    result = dict(user_id=actor.id, all_resources=False, owners_all=False, warehouses_all=False,
        source_digest=digest, source_changed=changed, binding=binding, business_user=None,
        business_admin=False, binding_error=None, owners=[], warehouses=[], version=row["lock_version"] if row else 0)
    if changed:
        result["binding_error"] = "业务库来源已变化，请管理员重新核对并绑定"
    elif binding and resolve:
        try:
            result.update(await user_scope(settings, binding, digest))
        except AppError as error:
            if error.status_code != 403:
                raise
            result["binding_error"] = error.message
    result.pop("business_tenant_id", None)
    return result


@router.get("/scope", summary="查看本人绑定业务账号和实时业务权限，超管也必须绑定")
async def own_scope(actor: Actor, db: Database, request: Request):
    return await effective_scope(db, request.app.state.settings, actor)


@router.get("/resources", summary="按本人绑定业务用户的实时权限分页读取目录")
async def resources(actor: Actor, db: Database, request: Request,
    kind: Annotated[Literal["owner", "warehouse"], Query()],
    page: Annotated[int, Query(ge=1, le=100000)] = 1,
    query: Annotated[str, Query(max_length=100)] = ""):
    scope = await effective_scope(db, request.app.state.settings, actor, resolve=False)
    return await resource_page(request.app.state.settings, kind, page, query, scope)


@router.get("/accounts", summary="超管按账号或昵称前缀查找有效业务账号，仅返回绑定所需身份")
async def accounts(actor: Actor, request: Request,
    page: Annotated[int, Query(ge=1, le=100000)] = 1,
    query: Annotated[str, Query(max_length=100)] = ""):
    administrator(actor)
    return await account_page(request.app.state.settings, page, query)


@router.get("/accounts/{account_id}/scope", summary="超管预览所选业务用户的实时货主和仓库权限")
async def account_scope(account_id: PathId, actor: Actor, request: Request):
    administrator(actor)
    _, digest = source_settings(request.app.state.settings)
    result = await user_scope(request.app.state.settings, dict(id=str(account_id)), digest)
    result.pop("business_tenant_id", None)
    return dict(**result, source_digest=digest)


@router.get("/bindings", summary="超管批量读取当前用户列表的业务账号绑定，不逐个解析权限")
async def bindings(actor: Actor, db: Database, request: Request,
    user_ids: Annotated[list[ResourceId], Query(min_length=1, max_length=100)]):
    administrator(actor)
    if any(int(value) >= 2**63 for value in user_ids):
        raise AppError(422, "business_user_id_invalid", "中台用户ID超出范围")
    _, digest = source_settings(request.app.state.settings)
    rows = (await db.execute(sa.select(business_scope).where(common_filter(business_scope),
        business_scope.c.id.in_([int(value) for value in user_ids])))).mappings().all()
    await db.rollback()
    selected = {str(row["id"]): row for row in rows if row["business_user_id"]}
    account_ids = {row["business_user_id"] for row in selected.values() if row["source_digest"] == digest}
    accounts_by_id = await account_summaries(request.app.state.settings, account_ids, digest)
    items = []
    for user_id in dict.fromkeys(user_ids):
        row = selected.get(user_id)
        account = (accounts_by_id.get(str(row["business_user_id"]))
            if row and row["source_digest"] == digest else None)
        items.append(dict(user_id=user_id,
            account={key: account[key] for key in ("id", "username", "display_name", "status")} if account else
                dict(id=str(row["business_user_id"]), username="", display_name="", status=1) if row else None,
            unavailable=bool(row and (not account or not account["active"]))))
    return dict(items=items)


@router.get("/users/{user_id}/scope", summary="超管查看任意有效中台用户的业务账号绑定及权限")
async def user_binding(user_id: PathId, actor: Actor, db: Database, request: Request):
    administrator(actor)
    target = await target_principal(request, user_id)
    return await effective_scope(db, request.app.state.settings, target)


@router.post("/users/{user_id}/scope", summary="超管绑定或解绑业务账号，含中台超管本人，禁止手工扩大业务权限")
async def save_scope(user_id: PathId, body: ScopeInput, actor: Actor, db: Database, request: Request):
    administrator(actor)
    await target_principal(request, user_id)
    _, digest = source_settings(request.app.state.settings)
    if body.source_digest != digest:
        raise AppError(409, "business_source_changed", "业务库来源已变化，请重新打开绑定窗口")
    binding = body.binding.model_dump() if body.binding else None
    resolved = None
    if binding:
        resolved = await user_scope(request.app.state.settings, binding, digest)
    row = (await db.execute(sa.select(business_scope).where(common_filter(business_scope),
        business_scope.c.id == user_id).with_for_update())).mappings().one_or_none()
    if body.version != (row["lock_version"] if row else 0):
        raise AppError(409, "business_scope_changed", "用户业务绑定已变化，请重新打开窗口")
    values = dict(source_digest=digest, owners=None, warehouses=None,
        business_user_id=int(binding["id"]) if binding else 0,
        business_tenant_id=resolved["business_tenant_id"] if resolved else 0,
        business_system="AMS" if binding else "")
    if row:
        await db.execute(business_scope.update().where(common_filter(business_scope), business_scope.c.id == user_id)
            .values(**values, **modification(actor)))
    else:
        await db.execute(business_scope.insert().values(id=user_id, **values, lock_version=1, **author(actor)))
    await audit_action(db, request, actor, "business:identity:replace", user_id,
        dict(previous_binding=stored_binding(row), binding=binding, source_digest=digest, identity_confirmed=True))
    await db.commit()
    return dict(version=body.version + 1)
