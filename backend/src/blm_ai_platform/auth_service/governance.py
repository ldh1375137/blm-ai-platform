"""业务连接与应用资源管理"""

import secrets
from datetime import UTC, datetime
from typing import Annotated, Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.dialects.mysql import insert

from blm_ai_platform.auth_service.governance_models import (
    client_application, connector, delegation, permission_log, resource, resource_access, access_group,
)
from blm_ai_platform.auth_service.routes import CurrentAccount, Database
from blm_ai_platform.auth_service.permissions import lock_admin
from blm_ai_platform.shared.authorization import capable, require_capability, require_resource, matches
from blm_ai_platform.shared.browser_auth import protect_browser_request
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.context import request_context

router = APIRouter(prefix="/api/v1/permissions", tags=["permission-governance"], dependencies=[Depends(protect_browser_request)])
ACTIONS = {
    "model":{"invoke"},
    "agent": {"view","edit","run","publish","approve","manage_access"},
    "flow": {"view","edit","run","publish","resume","cancel","manage_access"},
    "kb": {"view","search","edit","upload","download","manage_access"},
    "app": {"view","edit","key_manage","manage_access"},
    "connector": {"view_metadata","edit_connection","use_credential","create_credential","update_credential","delete_credential","manage_access"},
    "mcp_server": {"view","edit","publish","use_credential","manage_access"},
}


def now():
    return datetime.now(UTC).replace(tzinfo=None, microsecond=0)


def active(t):
    return sa.and_(t.c.tenant_id == 0, t.c.is_deleted == 0)


def author(actor):
    return dict(create_user_id=actor.id, create_user_name=actor.username,
        modify_user_id=actor.id, modify_user_name=actor.username)


async def log(db, actor, action, target, details):
    context=request_context.get()
    await db.execute(permission_log.insert().values(id=secrets.randbelow(2**63-1)+1,
        action=action, target_id=target, details=details,request_id=context.request_id if context else "", **author(actor)))


@router.get("/logs", summary="限定管理范围的权限变更元数据")
async def logs(actor:CurrentAccount,db:Database,page:int=Query(1,ge=1), action: Annotated[str, Query(max_length=128)] = ""):
    require_capability(actor,"log:metadata:read")
    cond=[active(permission_log)]
    if not actor.admin:cond.append(permission_log.c.create_user_id==actor.id)
    if action.strip():
        cond.append(permission_log.c.action.startswith(action.strip(), autoescape=True))
    rows=(await db.execute(sa.select(permission_log).where(*cond).order_by(permission_log.c.id.desc()).offset((page-1)*10).limit(10))).mappings().all()
    return {"items":[dict(id=str(r["id"]),action=r["action"],target_id=str(r["target_id"]),actor=r["create_user_name"],
        created_at=r["create_date"].isoformat()+"Z",details=r["details"]) for r in rows],
        "total":await db.scalar(sa.select(sa.func.count()).select_from(permission_log).where(*cond))}


class ResourceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1,max_length=100)
    code: str = Field(min_length=3,max_length=64,pattern=r"^[a-z][a-z0-9_-]*$")


class ApplicationInput(ResourceInput):
    purpose: str = Field(default="", max_length=300)


class ApplicationEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    version: int = Field(ge=0)
    name: str = Field(min_length=1, max_length=100)
    purpose: str = Field(default="", max_length=300)


def application_resources(actor):
    return sa.and_(active(resource), resource.c.environment == actor.environment, resource.c.resource_type == "app")


@router.post("/applications", summary="创建应用，创建者只获得查看编辑动作")
async def create_application(body:ApplicationInput,actor:CurrentAccount,db:Database,request:Request):
    await lock_admin(db,actor)
    require_capability(actor,"app:create")
    ident=secrets.randbelow(2**63-1)+1
    env={"local":1,"test":2,"production":3}[request.app.state.settings.environment]
    await db.execute(client_application.insert().values(id=ident,name=body.name,code=body.code,
        responsible_user_id=actor.id,department_id=actor.department_id,status=1,**author(actor)))
    await db.execute(resource.insert().values(id=secrets.randbelow(2**63-1)+1,resource_type="app",resource_id=ident,
        environment=env,name=body.name,responsible_user_id=actor.id,status=1,
        configuration={"purpose": body.purpose.strip()},**author(actor)))
    for action in ("view","edit"):
        await db.execute(resource_access.insert().values(id=secrets.randbelow(2**63-1)+1,subject_type=1,subject_id=actor.id,
            resource_type="app",resource_id=ident,environment=env,action=action,valid_until=datetime(2999,1,1),status=1,reason="creator",**author(actor)))
    roots=(await db.execute(sa.select(delegation).where(active(delegation),
        delegation.c.status==1,delegation.c.valid_until>now()).with_for_update())).mappings().all()
    for root in roots:
        if root["subjects"]!=["*"]:continue
        scopes=list(root["resources"] or [])+[dict(resource_type="app",resource_id=str(ident),environment=env,action=a) for a in ACTIONS["app"]]
        await db.execute(delegation.update().where(delegation.c.id==root["id"]).values(resources=scopes))
        await db.execute(resource_access.insert().values(id=secrets.randbelow(2**63-1)+1,subject_type=1,subject_id=root["admin_user_id"],
            resource_type="app",resource_id=ident,environment=env,action="manage_access",valid_until=root["valid_until"],status=1,
            reason="root-resource-management",**author(actor)))
    await log(db,actor,"app:create",ident,{"name":body.name});await db.commit();return {"id":str(ident)}


@router.get("/applications", summary="读取本人有查看资格的应用")
async def applications(actor:CurrentAccount,db:Database,page:int=Query(1,ge=1),query:str=Query("",max_length=100)):
    require_capability(actor,"app:read")
    ids=[int(v["resource_id"]) for v in actor.resource_access if v["resource_type"]=="app" and v["environment"]==actor.environment and v["action"] in {"view","manage_access"}]
    cond=[active(client_application),client_application.c.id.in_(ids)]
    if query.strip():cond.append(client_application.c.name.startswith(query.strip(),autoescape=True))
    rows=(await db.execute(sa.select(client_application).where(*cond).order_by(client_application.c.id.desc()).offset((page-1)*10).limit(10))).mappings().all()
    configs = {}
    if rows:
        configs = dict((await db.execute(sa.select(resource.c.resource_id, resource.c.configuration).where(
            application_resources(actor),
            resource.c.resource_id.in_([row["id"] for row in rows])))).all())
    return {"items": [dict(id=str(row["id"]), name=row["name"], code=row["code"], status=row["status"],
        version=row["lock_version"], responsible_user_id=str(row["responsible_user_id"]),
        department_id=str(row["department_id"]), purpose=(configs.get(row["id"]) or {}).get("purpose", ""))
        for row in rows], "total": await db.scalar(sa.select(sa.func.count()).select_from(client_application).where(*cond))}


@router.post("/applications/{app_id}/profile", summary="应用维护人更新名称和用途")
async def edit_application(app_id: int, body: ApplicationEdit, actor: CurrentAccount, db: Database):
    await lock_admin(db, actor)
    require_capability(actor, "app:edit")
    require_resource(actor, "app", app_id, "edit")
    row = (await db.execute(sa.select(client_application).where(
        active(client_application), client_application.c.id == app_id).with_for_update())).mappings().one_or_none()
    if not row or row["lock_version"] != body.version:
        raise AppError(409, "app_changed", "应用已变化，请刷新后重试")
    metadata = (await db.execute(sa.select(resource).where(
        application_resources(actor), resource.c.resource_id == app_id).with_for_update())).mappings().one_or_none()
    if not metadata:
        raise AppError(404, "app_resource_missing", "当前环境未配置此应用")
    config = {**(metadata["configuration"] or {}), "purpose": body.purpose}
    await db.execute(client_application.update().where(client_application.c.id == app_id).values(
        name=body.name, lock_version=body.version + 1))
    await db.execute(resource.update().where(resource.c.id == metadata["id"]).values(
        name=body.name, configuration=config))
    await log(db, actor, "app:profile", app_id, {"name": body.name, "purpose_changed":
        (metadata["configuration"] or {}).get("purpose", "") != body.purpose})
    await db.commit()
    return {"version": body.version + 1}


class StatusInput(BaseModel):
    model_config=ConfigDict(extra="forbid")
    version:int=Field(ge=0)
    status:Literal[0,1]


@router.post("/applications/{app_id}/status", summary="按应用编辑动作启停，停用阻断所属Key")
async def application_status(app_id:int,body:StatusInput,actor:CurrentAccount,db:Database):
    await lock_admin(db,actor)
    require_capability(actor,"app:edit");require_resource(actor,"app",app_id,"edit")
    row=(await db.execute(sa.select(client_application).where(active(client_application),client_application.c.id==app_id).with_for_update())).mappings().one_or_none()
    if not row or row["lock_version"]!=body.version:raise AppError(409,"app_changed","应用已变化")
    await db.execute(client_application.update().where(client_application.c.id==app_id).values(status=body.status,lock_version=body.version+1))
    await db.execute(resource.update().where(active(resource),resource.c.environment==actor.environment,resource.c.resource_type=="app",resource.c.resource_id==app_id).values(status=body.status))
    await log(db,actor,"app:status",app_id,{"status":body.status});await db.commit();return {"version":body.version+1}


@router.get("/connections", summary="读取有资格的连接元数据，不返回凭据")
async def connections(actor:CurrentAccount,db:Database,page:int=Query(1,ge=1),query:str=Query("",max_length=100)):
    require_capability(actor,"connector:read")
    ids=[int(v["resource_id"]) for v in actor.resource_access if v["resource_type"]=="connector" and v["environment"]==actor.environment and v["action"] in {"view_metadata","edit_connection"}]
    cond=[active(connector),connector.c.id.in_(ids)]
    if query.strip():cond.append(connector.c.name.startswith(query.strip(),autoescape=True))
    rows=(await db.execute(sa.select(connector).where(*cond).order_by(connector.c.id.desc()).offset((page-1)*10).limit(10))).mappings().all()
    return {"items":[dict(id=str(r["id"]),name=r["name"],system=r["system"],environment=r["environment"],
        auth_mode=r["auth_mode"],status=r["status"],version=r["lock_version"]) for r in rows],"total":await db.scalar(sa.select(sa.func.count()).select_from(connector).where(*cond))}


@router.post("/connections/{connector_id}/status", summary="维护连接启停，不改变业务用户身份")
async def connection_status(connector_id:int,body:StatusInput,actor:CurrentAccount,db:Database):
    await lock_admin(db,actor)
    require_capability(actor,"connector:edit");require_resource(actor,"connector",connector_id,"edit_connection")
    row=(await db.execute(sa.select(connector).where(active(connector),connector.c.id==connector_id).with_for_update())).mappings().one_or_none()
    if not row or row["lock_version"]!=body.version:raise AppError(409,"connector_changed","连接已变化")
    await db.execute(connector.update().where(connector.c.id==connector_id).values(status=body.status,lock_version=body.version+1))
    await db.execute(resource.update().where(active(resource),resource.c.environment==actor.environment,resource.c.resource_type=="connector",resource.c.resource_id==connector_id).values(status=body.status))
    await log(db,actor,"connector:status",connector_id,{"status":body.status});await db.commit();return {"version":body.version+1}


@router.get("/groups",summary="可用于收窄Key模型范围的访问组，不返回任何凭据")
async def groups(actor:CurrentAccount,db:Database,page:int=Query(1,ge=1)):
    require_capability(actor,"key:manage")
    cond=[active(access_group)]
    if not actor.admin:cond.append(access_group.c.user_id==actor.id)
    rows=(await db.execute(sa.select(access_group).where(*cond).order_by(access_group.c.id.desc()).offset((page-1)*10).limit(10))).mappings().all()
    return {"items":[dict(id=str(v["id"]),name=v["name"],resources=v["resources"] or [],status=v["status"],version=v["lock_version"],
        valid_until=v["valid_until"].isoformat()+"Z",user_id=str(v["user_id"])) for v in rows],
        "total":await db.scalar(sa.select(sa.func.count()).select_from(access_group).where(*cond))}


@router.post("/groups/{group_id}/disable",summary="停用访问组，后续Key调用拒绝使用")
async def disable_group(group_id:int,body:StatusInput,actor:CurrentAccount,db:Database):
    await lock_admin(db,actor)
    require_capability(actor,"access:manage")
    group=(await db.execute(sa.select(access_group).where(active(access_group),access_group.c.id==group_id).with_for_update())).mappings().one_or_none()
    if not group or group["lock_version"]!=body.version:raise AppError(409,"group_changed","访问组已变化")
    if not actor.admin and group["create_user_id"]!=actor.id:raise AppError(403,"group_scope_denied","没有访问组维护资格")
    if body.status!=0:raise AppError(422,"group_approval_required","历史访问组仅可停用")
    await db.execute(access_group.update().where(access_group.c.id==group_id).values(status=0,lock_version=body.version+1))
    await log(db,actor,"access_group:disable",group_id,{})
    await db.commit();return {"status":"disabled"}
