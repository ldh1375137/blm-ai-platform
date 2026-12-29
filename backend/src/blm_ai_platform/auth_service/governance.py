"""权限申请、受控转授权与资源目录，所有决定保留来源与修改日志"""

import hashlib
import secrets
from datetime import UTC, datetime
from typing import Annotated, Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy.dialects.mysql import insert

from blm_ai_platform.auth_service.governance_models import (
    approval, client_application, connector, delegation, log_scope, permission_log, resource, resource_access,
    user_permission, access_group,
)
from blm_ai_platform.auth_service.models import auth_role, auth_user_role, platform_user
from blm_ai_platform.auth_service.routes import CurrentAccount, Database, SessionStore, session_key, limit_login, password_matches
from blm_ai_platform.auth_service.system_catalog import PERMISSIONS
from blm_ai_platform.auth_service.system_models import role_permission
from blm_ai_platform.auth_service.permissions import lock_admin
from blm_ai_platform.shared.authorization import capable, require_capability, require_resource, matches
from blm_ai_platform.shared.browser_auth import protect_browser_request
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.context import request_context
from blm_ai_platform.shared.db.schema import schema_revision_supported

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


async def require_step_up(request, redis):
    if not await redis.get(request.app.state.storage.redis_key("permission-step-up:"+str(session_key(request)))):
        raise AppError(403, "step_up_required", "请先在权限中心完成本人身份再次确认")


class StepUp(BaseModel):
    proof: str = Field(min_length=32, max_length=80)


class LocalStepUp(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    password: SecretStr = Field(min_length=1, max_length=128)


@router.post("/step-up/local-password", summary="仅本地环境使用已有本地密码再次确认本人，不初始化密码")
async def local_step_up(body:LocalStepUp,actor:CurrentAccount,request:Request,redis:SessionStore,db:Database):
    if request.app.state.settings.environment!="local":
        raise AppError(403,"local_step_up_only","密码再次确认仅限本地环境；其他环境使用企业身份确认")
    await limit_login(request,redis,actor.username)
    valid=await password_matches(body.password.get_secret_value(),actor)
    if not valid or actor.local_status!=1:
        raise AppError(403,"step_up_failed","本地密码不正确或本地登录已停用")
    await redis.set(request.app.state.storage.redis_key("permission-step-up:"+str(session_key(request))),"1",ex=300)
    await log(db,actor,"permission:step-up",actor.id,{"method":"local-password"})
    await db.commit()
    return {"valid_seconds":300}


@router.post("/step-up", summary="消费绑定当前员工及会话的飞书扫码证明，敏感操作确认有效五分钟")
async def step_up(body: StepUp, actor: CurrentAccount, request: Request, redis: SessionStore):
    key = request.app.state.storage.redis_key("key-reveal-proof:"+hashlib.sha256(body.proof.encode()).hexdigest())
    if await redis.getdel(key) != f"{actor.id}:{session_key(request)}":
        raise AppError(403, "step_up_required", "扫码证明失效或身份不一致")
    await redis.set(request.app.state.storage.redis_key("permission-step-up:"+str(session_key(request))), "1", ex=300)
    return {"valid_seconds": 300}


class GrantRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    kind: Literal["permission", "resource", "roles", "delegation", "log_scope", "access_group", "role_definition"]
    target_user_id: int = Field(gt=0, le=2**63-1)
    payload: dict
    valid_until: AwareDatetime
    reason: str = Field(min_length=1, max_length=300)
    request_key: str = Field(min_length=16, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=0)
    approve: bool
    reason: str = Field(min_length=1, max_length=300)


async def subject(db, user_id):
    row = (await db.execute(sa.select(platform_user).where(active(platform_user), platform_user.c.id == user_id,
        platform_user.c.status == 1).with_for_update())).mappings().one_or_none()
    if not row:
        raise AppError(404, "subject_unavailable", "目标用户不存在或已停用")
    return row


async def boundary(db, actor, target, permissions=(), roles=(), scopes=(), until=None):
    rows = (await db.execute(sa.select(delegation).where(active(delegation), delegation.c.status == 1,
        delegation.c.admin_user_id == actor.id, delegation.c.valid_until > now()).with_for_update())).mappings().all()
    for row in rows:
        if until and until > row["valid_until"]:
            continue
        if not (str(target["id"]) in (row["subjects"] or []) or str(target["department_id"]) in (row["departments"] or [])
                or row["subjects"] == ["*"]):
            continue
        if any(not matches(row["permissions"] or [], c) for c in permissions):
            continue
        if roles and row["roles"] != ["*"] and not set(map(str,roles)) <= set(row["roles"] or []):
            continue
        if any(v not in (row["resources"] or []) for v in scopes):
            continue
        return row["id"]
    raise AppError(403, "delegation_limit", "目标、动作或有效期超过可授予范围")


def checked_scope(payload):
    if not isinstance(payload,dict) or set(payload) != {"resource_type","resource_id","environment","action"}:
        raise AppError(422, "invalid_resource_scope", "资源授权须包含类型、对象ID、环境与动作")
    if not isinstance(payload["resource_type"],str) or not isinstance(payload["action"],str) or payload["resource_type"] not in ACTIONS or payload["action"] not in ACTIONS[payload["resource_type"]]:
        raise AppError(422, "invalid_resource_action", "资源类型或动作无效")
    if type(payload["environment"]) is not int or payload["environment"] not in (1,2,3):
        raise AppError(422, "invalid_environment", "环境无效")
    if not str(payload["resource_id"]).isdigit() or not 0 < int(payload["resource_id"]) < 2**63:
        raise AppError(422, "invalid_resource_id", "资源ID无效")
    return {**payload, "resource_id": str(payload["resource_id"])}


async def check_resource(db, scope):
    if scope["resource_type"]=="model":
        row=await db.scalar(sa.text("SELECT id FROM fd_model_product WHERE tenant_id=0 AND is_deleted=0 AND status=1 AND id=:i"),dict(i=int(scope["resource_id"])))
        if not row:raise AppError(404,"model_unavailable","模型不可用")
        return
    row = await db.scalar(sa.select(resource.c.id).where(active(resource), resource.c.status == 1,
        resource.c.resource_type == scope["resource_type"], resource.c.resource_id == int(scope["resource_id"]),
        resource.c.environment == scope["environment"]))
    if not row:
        raise AppError(404, "resource_unavailable", "资源未登记或已停用")


@router.get("/catalog", summary="固定能力、资源动作与本人有效授权来源")
async def catalog(actor: CurrentAccount,db:Database):
    tools=(await db.scalars(sa.text("SELECT DISTINCT name FROM fd_mcp_tool_version WHERE tenant_id=0 AND is_deleted=0"))).all()
    permissions={**PERMISSIONS,**{"tool:"+name+":call":"调用工具："+name for name in tools}}
    boundaries=(await db.execute(sa.select(delegation.c.resources).where(active(delegation),delegation.c.status==1,
        delegation.c.admin_user_id==actor.id,delegation.c.valid_until>now()))).scalars().all()
    return dict(delegable_scopes=[scope for values in boundaries for scope in (values or [])],permissions=[dict(code=k,name=v) for k,v in permissions.items()], actions={k:sorted(v) for k,v in ACTIONS.items()},
        sources=actor.permission_sources, resource_access=actor.resource_access,
        roles=[dict(id=str(v.id),name=v.name) for v in (await db.execute(sa.select(auth_role.c.id,auth_role.c.name).where(active(auth_role),auth_role.c.status==1,auth_role.c.id!=4))).all()])


@router.get("/resources", summary="分页查询本人可管理或使用的资源")
async def resources(actor: CurrentAccount, db: Database, page: int = Query(1,ge=1), query: str = ""):
    cond = [active(resource)]
    if not actor.admin:
        cond.append(sa.or_(sa.false(),*[sa.and_(resource.c.resource_type==v["resource_type"],
            resource.c.resource_id==int(v["resource_id"]),resource.c.environment==v["environment"]) for v in actor.resource_access]))
    if query.strip():cond.append(resource.c.name.startswith(query.strip(),autoescape=True))
    rows=(await db.execute(sa.select(resource).where(*cond).order_by(resource.c.id.desc()).offset((page-1)*20).limit(20))).mappings().all()
    return dict(items=[dict(id=str(r["id"]),resource_type=r["resource_type"],resource_id=str(r["resource_id"]),
        name=r["name"],environment=r["environment"],status=r["status"]) for r in rows],
        total=await db.scalar(sa.select(sa.func.count()).select_from(resource).where(*cond)),page=page,page_size=20)


@router.get("/requests", summary="本人申请或有审批资格的待审记录")
async def requests(actor: CurrentAccount, db: Database, page: int = Query(1,ge=1), pending: bool = False):
    cond=[active(approval)]
    if pending:
        require_capability(actor,"admin:approval:decide")
        cond += [approval.c.status==1,approval.c.requested_by!=actor.id,approval.c.target_user_id!=actor.id]
        if not actor.admin:
            cond.append(approval.c.target_user_id.in_(sa.select(platform_user.c.id).where(
                sa.or_(platform_user.c.id.in_(actor.management_user_ids),
                    platform_user.c.department_id.in_(actor.management_department_ids)))))
    else:cond.append(approval.c.requested_by==actor.id)
    rows=(await db.execute(sa.select(approval).where(*cond).order_by(approval.c.id.desc()).offset((page-1)*20).limit(20))).mappings().all()
    items=[]
    for r in rows:
        payload={**r["payload"]}
        if "role_ids" in payload:payload["role_ids"]=[str(v) for v in payload["role_ids"]]
        if "role_id" in payload:payload["role_id"]=str(payload["role_id"])
        items.append(dict(id=str(r["id"]),kind=r["kind"],target_user_id=str(r["target_user_id"]),payload=payload,
        reason=r["reason"],status=r["status"],version=r["lock_version"],valid_until=r["valid_until"].isoformat()+"Z",
        decision_note=r["decision_note"],requested_by=str(r["requested_by"])))
    return dict(items=items,
        total=await db.scalar(sa.select(sa.func.count()).select_from(approval).where(*cond)),page=page,page_size=20)


@router.post("/requests", summary="申请个人权限、资源访问或敏感管理授权，不即时生效")
async def apply(body: GrantRequest, actor: CurrentAccount, db: Database):
    await lock_admin(db,actor)
    expires=body.valid_until.astimezone(UTC).replace(tzinfo=None)
    if expires<=now():raise AppError(422,"invalid_expiry","有效期必须晚于当前时间")
    await subject(db,body.target_user_id)
    if body.target_user_id!=actor.id:require_capability(actor,"admin:approval:decide")
    payload=body.payload
    registered=set(PERMISSIONS)
    if body.kind in {"role_definition","delegation"}:
        registered.update("tool:"+name+":call" for name in (await db.scalars(sa.text(
            "SELECT DISTINCT name FROM fd_mcp_tool_version WHERE tenant_id=0 AND is_deleted=0"))).all())
    if body.kind=="permission":
        remote_code=payload.get("permission","")
        remote_name=remote_code[5:-5] if isinstance(remote_code,str) and remote_code.startswith("tool:") and remote_code.endswith(":call") else ""
        known_remote=await db.scalar(sa.text("SELECT id FROM fd_mcp_tool_version WHERE tenant_id=0 AND is_deleted=0 AND name=:n LIMIT 1"),dict(n=remote_name)) if remote_name else None
        if set(payload)!={"permission"} or not isinstance(payload["permission"],str) or (payload["permission"] not in PERMISSIONS and not known_remote):
            raise AppError(422,"invalid_permission","请选择已登记权限码")
    elif body.kind=="resource":
        payload=checked_scope(payload);await check_resource(db,payload)
    elif body.kind=="roles":
        if set(payload)!={"role_ids"} or not isinstance(payload["role_ids"],list) or not payload["role_ids"] or len(payload["role_ids"])>100 or any(not (type(v) is int or isinstance(v,str) and v.isascii() and v.isdigit() and len(v)<=19) or not 0<int(v)<2**63 or int(v)==4 for v in payload["role_ids"]):
            raise AppError(422,"invalid_roles","请选择角色")
        payload={"role_ids":[int(v) for v in payload["role_ids"]]}
    elif body.kind=="role_definition":
        if set(payload)!={"role_id","permissions"} or not (type(payload["role_id"]) is int or isinstance(payload["role_id"],str) and payload["role_id"].isascii() and payload["role_id"].isdigit() and len(payload["role_id"])<=19) or not 0<int(payload["role_id"])<2**63 or int(payload["role_id"])==4:
            raise AppError(422,"invalid_role","请选择非根管理员角色")
        payload={**payload,"role_id":int(payload["role_id"])}
        if not isinstance(payload["permissions"],list) or len(payload["permissions"])>1000 or any(not isinstance(c,str) or c not in registered or c=="*" for c in payload["permissions"]):
            raise AppError(422,"invalid_permission","角色能力无效")
        role_version=await db.scalar(sa.select(auth_role.c.lock_version).where(active(auth_role),auth_role.c.id==payload["role_id"]))
        if role_version is None:raise AppError(404,"role_missing","角色不存在")
        payload={**payload,"expected_version":role_version}
    elif body.kind=="delegation":
        if set(payload)!={"departments","roles","permissions","resources","subjects"}:
            raise AppError(422,"invalid_delegation","委派字段不完整")
        for k in payload:
            if not isinstance(payload[k],list) or len(payload[k])>500:raise AppError(422,"invalid_delegation","委派范围必须为列表")
        if any(not isinstance(c,str) or c not in registered for c in payload["permissions"]):raise AppError(422,"invalid_permission","委派含未知权限")
        if any(not isinstance(v,str) or not v.isdigit() or not 0<int(v)<2**63 for k in ("departments","subjects","roles") for v in payload[k]):
            raise AppError(422,"invalid_delegation","用户、部门和角色须明确列举ID")
        payload["resources"]=[checked_scope(v) for v in payload["resources"]]
    elif body.kind=="log_scope":
        if set(payload)!={"data_kind","users","departments"} or not isinstance(payload["data_kind"],str) or payload["data_kind"] not in {"metadata","content","cost","export"}:
            raise AppError(422,"invalid_log_scope","日志范围无效")
        if any(not isinstance(payload[k],list) or len(payload[k])>500 or any(not isinstance(v,str) or not v.isdigit() for v in payload[k]) for k in ("users","departments")):
            raise AppError(422,"invalid_log_scope","日志范围须列举用户、部门ID")
    elif body.kind=="access_group":
        if set(payload)!={"name","resources"} or not isinstance(payload["name"],str) or not 1<=len(payload["name"].strip())<=100 or not isinstance(payload["resources"],list) or len(payload["resources"])>500:raise AppError(422,"invalid_access_group","访问组格式无效")
        payload["resources"]=[checked_scope(v) for v in payload["resources"]]
    existing=(await db.execute(sa.select(approval).where(active(approval),approval.c.requested_by==actor.id,
        approval.c.request_key==body.request_key))).mappings().one_or_none()
    if existing:
        if existing["kind"]!=body.kind or existing["target_user_id"]!=body.target_user_id or {k:v for k,v in existing["payload"].items() if k!="expected_version"}!={k:v for k,v in payload.items() if k!="expected_version"} or existing["valid_until"]!=expires or existing["reason"]!=body.reason:
            raise AppError(409,"request_key_conflict","幂等键已用于不同申请")
        return {"id":str(existing["id"]),"replayed":True}
    ident=secrets.randbelow(2**63-1)+1
    await db.execute(approval.insert().values(id=ident,kind=body.kind,requested_by=actor.id,target_user_id=body.target_user_id,
        payload=payload,reason=body.reason,status=1,valid_until=expires,request_key=body.request_key,**author(actor)))
    await log(db,actor,"permission:request",ident,dict(kind=body.kind,target=str(body.target_user_id)))
    await db.commit();return {"id":str(ident),"replayed":False}


@router.post("/requests/{request_id}/decide", summary="独立审批、当前委派复查与落权同事务提交")
async def decide(request_id:int,body:Decision,actor:CurrentAccount,db:Database,request:Request,redis:SessionStore):
    await lock_admin(db,actor)
    require_capability(actor,"admin:approval:decide")
    row=(await db.execute(sa.select(approval).where(active(approval),approval.c.id==request_id).with_for_update())).mappings().one_or_none()
    if not row or row["status"]!=1 or row["lock_version"]!=body.version:raise AppError(409,"approval_changed","申请已变化")
    if actor.id in (row["requested_by"],row["target_user_id"]):raise AppError(403,"self_approval","不得审批本人发起或授予本人的申请")
    target=await subject(db,row["target_user_id"]);payload=row["payload"];kind=row["kind"]
    if row["valid_until"]<=now():raise AppError(409,"approval_expired","申请已到期")
    if not body.approve:
        await boundary(db,actor,target,until=row["valid_until"])
    else:
        codes=[payload["permission"]] if kind=="permission" else []
        scopes=[payload] if kind=="resource" else payload.get("resources",[])
        roles=payload.get("role_ids",[])
        if kind in {"roles","delegation","log_scope","access_group","role_definition"} or any("*" in c or c.startswith(("credential:","business:identity:","admin:","system:role:","permission:")) or c=="role:assign" for c in codes):
            await require_step_up(request,redis)
        if kind=="permission":require_capability(actor,"permission:grant")
        if kind=="resource":
            require_capability(actor,"access:manage");await check_resource(db,payload)
            require_resource(actor,payload["resource_type"],payload["resource_id"],"manage_access",payload["environment"])
        if kind=="roles":
            require_capability(actor,"role:assign")
            codes=list((await db.scalars(sa.select(role_permission.c.permission).where(active(role_permission),
                role_permission.c.role_id.in_(roles)))).all())
        if kind=="role_definition":
            if not actor.admin:raise AppError(403,"role_definition_delegate","角色能力扩展仅由根管理员独立审批")
            require_capability(actor,"system:role:manage")
            roles=[payload["role_id"]];codes=payload["permissions"]
            if payload["role_id"] in actor.role_ids:
                raise AppError(403,"self_escalation","不得审批本人持有角色的能力变更")
            members=(await db.execute(sa.select(platform_user.c.id,platform_user.c.department_id).join(auth_user_role,
                auth_user_role.c.user_id==platform_user.c.id).where(active(platform_user),active(auth_user_role),
                auth_user_role.c.role_id==payload["role_id"]))).mappings().all()
            for member in members:await boundary(db,actor,member,codes,roles,until=row["valid_until"])
            current_version=await db.scalar(sa.select(auth_role.c.lock_version).where(active(auth_role),auth_role.c.status==1,auth_role.c.id==payload["role_id"]).with_for_update())
            if current_version is None or current_version!=payload["expected_version"]:
                raise AppError(409,"role_changed","角色已变化，请重新申请")
        if kind=="delegation":
            if not actor.admin:raise AppError(403,"delegation_chain_denied","新增管理员委派仅由根管理员独立审批，不支持再次转委派")
            require_capability(actor,"admin:delegation:manage");codes=payload["permissions"];roles=payload["roles"]
            # 委派本身不支持通配角色再委派，根委派仅由迁移建立
            if "*" in payload["subjects"] or "*" in roles:raise AppError(403,"unbounded_delegation","新委派必须明确列举主体和角色")
            for uid in payload["subjects"]:await subject(db,int(uid))
        if kind=="access_group" and any(v["resource_type"]=="model" for v in scopes):
            require_capability(actor,"model:read")
            # 访问组只能收窄持有人资格；不会代替模型订阅授权。
            source=await boundary(db,actor,target,codes,roles,[v for v in scopes if v["resource_type"]!="model"],row["valid_until"])
        else:source=await boundary(db,actor,target,codes,roles,scopes,row["valid_until"])
        if kind=="permission":
            stmt=insert(user_permission).values(id=secrets.randbelow(2**63-1)+1,user_id=target["id"],permission=payload["permission"],
                valid_until=row["valid_until"],status=1,approval_id=request_id,delegation_id=source,reason=row["reason"],**author(actor))
            await db.execute(stmt.on_duplicate_key_update(valid_until=row["valid_until"],status=1,is_deleted=0,
                approval_id=request_id,delegation_id=source,reason=row["reason"]))
        elif kind=="resource":
            stmt=insert(resource_access).values(id=secrets.randbelow(2**63-1)+1,subject_type=1,subject_id=target["id"],
                **{**payload,"resource_id":int(payload["resource_id"])},valid_until=row["valid_until"],status=1,
                approval_id=request_id,delegation_id=source,reason=row["reason"],**author(actor))
            await db.execute(stmt.on_duplicate_key_update(valid_until=row["valid_until"],status=1,is_deleted=0,approval_id=request_id,delegation_id=source))
        elif kind=="roles":
            available=set((await db.scalars(sa.select(auth_role.c.id).where(active(auth_role),auth_role.c.status==1,
                auth_role.c.id.in_(roles)))).all())
            if available!=set(roles) or 4 in roles:raise AppError(403,"protected_role","角色无效；超管角色不通过普通申请分配")
            for rid in roles:
                stmt=insert(auth_user_role).values(id=secrets.randbelow(2**63-1)+1,user_id=target["id"],role_id=rid,
                    valid_until=row["valid_until"],delegation_id=source,approval_id=request_id,**author(actor))
                await db.execute(stmt.on_duplicate_key_update(valid_until=row["valid_until"],delegation_id=source,is_deleted=0))
        elif kind=="role_definition":
            await db.execute(role_permission.update().where(active(role_permission),role_permission.c.role_id==payload["role_id"]).values(is_deleted=1))
            for code in set(codes):
                stmt=insert(role_permission).values(id=secrets.randbelow(2**63-1)+1,role_id=payload["role_id"],permission=code,**author(actor))
                await db.execute(stmt.on_duplicate_key_update(is_deleted=0))
            await db.execute(auth_role.update().where(auth_role.c.id==payload["role_id"]).values(lock_version=auth_role.c.lock_version+1))
        elif kind=="delegation":
            await db.execute(delegation.insert().values(id=secrets.randbelow(2**63-1)+1,admin_user_id=target["id"],
                **payload,valid_until=row["valid_until"],status=1,reason=row["reason"],**author(actor)))
        elif kind=="log_scope":
            require_capability(actor,"access:manage")
            if not actor.admin:raise AppError(403,"log_scope_delegate","日志跨人员授权仅由根授权管理员独立审批")
            await db.execute(log_scope.insert().values(id=secrets.randbelow(2**63-1)+1,subject_type=1,subject_id=target["id"],
                **payload,valid_until=row["valid_until"],status=1,**author(actor)))
        elif kind=="access_group":
            require_capability(actor,"access:manage")
            for scope in scopes:await check_resource(db,scope)
            await db.execute(access_group.insert().values(id=secrets.randbelow(2**63-1)+1,**payload,
                user_id=target["id"],approval_id=request_id,valid_until=row["valid_until"],status=1,**author(actor)))
    await db.execute(approval.update().where(approval.c.id==request_id).values(status=2 if body.approve else 3,
        decided_by=actor.id,decision_note=body.reason,lock_version=approval.c.lock_version+1))
    await log(db,actor,"permission:approve" if body.approve else "permission:reject",request_id,
        dict(kind=kind,target=str(target["id"]),reason=body.reason))
    await db.commit();return {"status":"approved" if body.approve else "rejected"}


@router.get("/grants", summary="分页查看本人授权，管理人员限定委派范围")
async def grants(actor:CurrentAccount,db:Database,page:int=Query(1,ge=1),target_user_id:int|None=None):
    uid=target_user_id or actor.id
    if uid!=actor.id:
        require_capability(actor,"access:manage")
        await boundary(db,actor,await subject(db,uid))
    items=[];total=0;offset=(page-1)*20
    for kind,t,field in (("permission",user_permission,"user_id"),("resource",resource_access,"subject_id"),
            ("delegation",delegation,"admin_user_id"),("log_scope",log_scope,"subject_id"),("roles",auth_user_role,"user_id")):
        cond=[active(t),t.c[field]==uid]
        if "subject_type" in t.c:cond.append(t.c.subject_type==1)
        count=await db.scalar(sa.select(sa.func.count()).select_from(t).where(*cond))
        total+=count
        if offset>=count:offset-=count;continue
        if len(items)>=20:continue
        rows=(await db.execute(sa.select(t).where(*cond).order_by(t.c.id.desc()).offset(offset).limit(20-len(items)))).mappings().all()
        offset=0
        for row in rows:
            details={k:v for k,v in row.items() if k in {"permission","resource_type","resource_id","action","environment","departments","users","data_kind","roles","permissions","resources","subjects","role_id","approval_id"}}
            for key in ("resource_id","approval_id","role_id"):
                if key in details:details[key]=str(details[key])
            status=row.get("status",1)
            if status==1 and row["valid_until"]<=now():status=5
            items.append(dict(id=str(row["id"]),kind=kind,status=status,valid_until=row["valid_until"].isoformat()+"Z",details=details))
    return {"items":items,"total":total,"page":page,"page_size":20}


@router.post("/revoke/{kind}/{grant_id}", summary="回收授权并保留历史，不恢复其他已撤销路径")
async def revoke(kind:Literal["permission","resource","delegation","log_scope","roles"],grant_id:int,actor:CurrentAccount,db:Database):
    await lock_admin(db,actor)
    require_capability(actor,"access:manage")
    t={"permission":user_permission,"resource":resource_access,"delegation":delegation,"log_scope":log_scope,"roles":auth_user_role}[kind]
    row=(await db.execute(sa.select(t).where(active(t),t.c.id==grant_id).with_for_update())).mappings().one_or_none()
    if not row:raise AppError(404,"grant_missing","授权不存在")
    if not actor.admin and row["create_user_id"]!=actor.id:raise AppError(403,"grant_scope_denied","不在可回收范围")
    if not actor.admin:
        uid=row.get("user_id",row.get("subject_id",row.get("admin_user_id",0)))
        target=await subject(db,uid)
        await boundary(db,actor,target)
    if kind=="roles" and row["role_id"]==4:raise AppError(403,"protected_root","根管理员角色不通过普通回收操作处理")
    values={"is_deleted":1} if kind=="roles" else {"status":0}
    await db.execute(t.update().where(t.c.id==grant_id).values(**values,lock_version=t.c.lock_version+1))
    if kind=="delegation":
        for child in (resource_access,user_permission):await db.execute(child.update().where(child.c.delegation_id==grant_id).values(status=0))
    await log(db,actor,"permission:revoke",grant_id,dict(kind=kind));await db.commit();return {"status":"revoked"}


@router.get("/logs", summary="限定管理范围的权限变更元数据")
async def logs(actor:CurrentAccount,db:Database,page:int=Query(1,ge=1)):
    require_capability(actor,"log:metadata:read")
    cond=[active(permission_log)]
    if not actor.admin:cond.append(permission_log.c.create_user_id==actor.id)
    rows=(await db.execute(sa.select(permission_log).where(*cond).order_by(permission_log.c.id.desc()).offset((page-1)*20).limit(20))).mappings().all()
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
    rows=(await db.execute(sa.select(client_application).where(*cond).order_by(client_application.c.id.desc()).offset((page-1)*20).limit(20))).mappings().all()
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
        raise AppError(404, "app_resource_missing", "当前环境没有登记此应用")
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
    rows=(await db.execute(sa.select(connector).where(*cond).order_by(connector.c.id.desc()).offset((page-1)*20).limit(20))).mappings().all()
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


class McpRegistration(BaseModel):
    server_id:int=Field(gt=0,le=2**63-1)


@router.post("/resources/mcp-server",summary="核对实际服务后登记权限对象，创建者仅获得查看编辑动作")
async def register_mcp(body:McpRegistration,actor:CurrentAccount,db:Database):
    await lock_admin(db,actor)
    require_capability(actor,"mcp:edit")
    source=(await db.execute(sa.text("SELECT id,name,create_user_id FROM fd_mcp_server WHERE tenant_id=0 AND is_deleted=0 AND id=:i"),dict(i=body.server_id))).mappings().one_or_none()
    if not source or (source["create_user_id"]!=actor.id and not actor.admin):
        raise AppError(403,"resource_registration_denied","只能登记本人创建或根管理员复核的服务")
    existing=await db.scalar(sa.select(resource.c.id).where(active(resource),resource.c.resource_type=="mcp_server",
        resource.c.resource_id==body.server_id,resource.c.environment==actor.environment).with_for_update())
    if existing:return {"id":str(existing),"replayed":True}
    ident=secrets.randbelow(2**63-1)+1
    await db.execute(resource.insert().values(id=ident,resource_type="mcp_server",resource_id=body.server_id,
        environment=actor.environment,name=source["name"],status=1,responsible_user_id=actor.id,**author(actor)))
    for action in ("view","edit"):
        await db.execute(resource_access.insert().values(id=secrets.randbelow(2**63-1)+1,subject_type=1,subject_id=actor.id,
            resource_type="mcp_server",resource_id=body.server_id,environment=actor.environment,action=action,
            valid_until=datetime(2999,1,1),status=1,reason="creator",**author(actor)))
    roots=(await db.execute(sa.select(delegation).where(active(delegation),delegation.c.status==1,
        delegation.c.valid_until>now()).with_for_update())).mappings().all()
    for root in roots:
        if root["subjects"]!=["*"]:continue
        scopes=list(root["resources"] or [])+[dict(resource_type="mcp_server",resource_id=str(body.server_id),environment=actor.environment,action=a) for a in ACTIONS["mcp_server"]]
        await db.execute(delegation.update().where(delegation.c.id==root["id"]).values(resources=scopes))
        for action in ("manage_access","view","edit","publish"):
            stmt=insert(resource_access).values(id=secrets.randbelow(2**63-1)+1,subject_type=1,subject_id=root["admin_user_id"],
                resource_type="mcp_server",resource_id=body.server_id,environment=actor.environment,action=action,
                valid_until=root["valid_until"],status=1,reason="root-resource-management",**author(actor))
            await db.execute(stmt.on_duplicate_key_update(status=1,is_deleted=0))
    await log(db,actor,"resource:register",body.server_id,{"resource_type":"mcp_server"})
    await db.commit();return {"id":str(ident),"replayed":False}


class AgentRegistration(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    agent_id: str = Field(pattern=r"^[1-9][0-9]{0,18}$")


@router.post("/resources/agent", summary="核对定义后登记Agent对象，创建者仅取得查看编辑动作")
async def register_agent(body: AgentRegistration, actor: CurrentAccount, db: Database, request: Request):
    if not request.app.state.settings.agent_definitions_enabled:
        raise AppError(404, "agent_definitions_disabled", "Agent定义管理尚未启用")
    if not schema_revision_supported(await db.scalar(sa.text("SELECT version_num FROM alembic_version")),
        agent_definitions_enabled=True):
        raise AppError(503, "agent_migration_required", "启用Agent定义管理前须完成0029迁移")
    if int(body.agent_id) >= 2**63:
        raise AppError(422, "agent_id_invalid", "AgentID超出范围")
    await lock_admin(db, actor)
    require_capability(actor, "agent:create")
    # 沿用权限写入串行锁；来源采用共享读锁，不扩大认证账号的写权限。
    source = (await db.execute(sa.text("SELECT id,name,create_user_id FROM fd_agent "
        "WHERE tenant_id=0 AND is_deleted=0 AND id=:i FOR SHARE"), dict(i=int(body.agent_id)))).mappings().one_or_none()
    if not source or (source["create_user_id"] != actor.id and not actor.admin):
        raise AppError(403, "resource_registration_denied", "只能登记本人创建或根管理员复核的Agent")
    existing = await db.scalar(sa.select(resource.c.id).where(active(resource), resource.c.resource_type == "agent",
        resource.c.resource_id == source["id"], resource.c.environment == actor.environment).with_for_update())
    if existing:
        # 重放只返回既有登记，不恢复已被回收的创建者授权。
        return dict(id=str(existing), replayed=True)
    ident = secrets.randbelow(2**63 - 1) + 1
    await db.execute(resource.insert().values(id=ident, resource_type="agent", resource_id=source["id"],
        environment=actor.environment, name=source["name"], status=1, responsible_user_id=source["create_user_id"], **author(actor)))
    for action in ("view", "edit"):
        await db.execute(resource_access.insert().values(id=secrets.randbelow(2**63 - 1) + 1, subject_type=1,
            subject_id=source["create_user_id"], resource_type="agent", resource_id=source["id"], environment=actor.environment,
            action=action, valid_until=datetime(2999, 1, 1), status=1, reason="creator", **author(actor)))
    roots = (await db.execute(sa.select(delegation).where(active(delegation), delegation.c.status == 1,
        delegation.c.valid_until > now()).with_for_update())).mappings().all()
    for root in roots:
        if root["subjects"] != ["*"]:
            continue
        scopes = list(root["resources"] or []) + [dict(resource_type="agent", resource_id=str(source["id"]),
            environment=actor.environment, action=action) for action in ACTIONS["agent"]]
        await db.execute(delegation.update().where(delegation.c.id == root["id"]).values(resources=scopes))
        for action in ("manage_access", "view", "edit", "publish"):
            statement = insert(resource_access).values(id=secrets.randbelow(2**63 - 1) + 1, subject_type=1,
                subject_id=root["admin_user_id"], resource_type="agent", resource_id=source["id"], environment=actor.environment,
                action=action, valid_until=root["valid_until"], status=1, reason="root-resource-management", **author(actor))
            # 创建者可能同时持有一个或多个根委派，合并有效期而不重复插入对象动作。
            await db.execute(statement.on_duplicate_key_update(
                valid_until=sa.func.greatest(resource_access.c.valid_until, root["valid_until"])))
    await log(db, actor, "resource:register", source["id"], dict(resource_type="agent"))
    await db.commit()
    return dict(id=str(ident), replayed=False)


class Cancellation(BaseModel):
    version:int=Field(ge=0)


@router.post("/requests/{request_id}/cancel",summary="申请人撤回尚未处理的权限申请")
async def cancel(request_id:int,body:Cancellation,actor:CurrentAccount,db:Database):
    await lock_admin(db,actor)
    row=(await db.execute(sa.select(approval).where(active(approval),approval.c.id==request_id,
        approval.c.requested_by==actor.id).with_for_update())).mappings().one_or_none()
    if not row or row["status"]!=1 or row["lock_version"]!=body.version:raise AppError(409,"approval_changed","申请已处理或变化")
    await db.execute(approval.update().where(approval.c.id==request_id).values(status=4,lock_version=body.version+1))
    await log(db,actor,"permission:cancel",request_id,{})
    await db.commit();return {"status":"cancelled"}


@router.get("/groups",summary="可用于收窄Key模型范围的访问组，不返回任何凭据")
async def groups(actor:CurrentAccount,db:Database,page:int=Query(1,ge=1)):
    require_capability(actor,"key:manage")
    cond=[active(access_group)]
    if not actor.admin:cond.append(access_group.c.user_id==actor.id)
    rows=(await db.execute(sa.select(access_group).where(*cond).order_by(access_group.c.id.desc()).offset((page-1)*20).limit(20))).mappings().all()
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
    if body.status!=0:raise AppError(422,"group_approval_required","访问组扩展或重新启用须重新申请独立审批")
    await db.execute(access_group.update().where(access_group.c.id==group_id).values(status=0,lock_version=body.version+1))
    await log(db,actor,"access_group:disable",group_id,{})
    await db.commit();return {"status":"disabled"}
