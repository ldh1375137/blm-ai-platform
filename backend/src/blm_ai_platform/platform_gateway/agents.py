"""M1 草稿与候选版本 API；不提供发布、执行或业务写工具入口。"""

from datetime import datetime, UTC
import hashlib
import json
from typing import Annotated

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query, Request
from pydantic import ValidationError

from blm_ai_platform.platform_gateway.access import (
    Database, Employee, Page, PathId, author, common_filter, iso_date, modification, available_route,
)
from blm_ai_platform.platform_gateway.access_models import model_product
from blm_ai_platform.platform_gateway.agent_models import agent, agent_audit, agent_version
from blm_ai_platform.platform_gateway.agent_runtime_models import agent_run
from blm_ai_platform.platform_gateway.agent_schemas import AgentCandidate, AgentCreate, AgentDelete, AgentDraft, AgentEdit, AgentLimits, AgentPreview, WorkflowDebug
from blm_ai_platform.platform_gateway.invocation import identifier
from blm_ai_platform.platform_gateway.skills import visible_to
from blm_ai_platform.platform_gateway.skill_models import skill, skill_version
from blm_ai_platform.shared.authorization import capable, require_capability, require_resource
from blm_ai_platform.shared.browser_auth import protect_browser_request
from blm_ai_platform.shared.context import get_request_context
from blm_ai_platform.shared.errors import AppError


async def enabled(request: Request):
    if not request.app.state.settings.agent_definitions_enabled:
        raise AppError(404, "agent_definitions_disabled", "Agent定义管理尚未启用")


router = APIRouter(prefix="/api/v1/agents", tags=["agents"],
    dependencies=[Depends(protect_browser_request), Depends(enabled)])
PageSize = Annotated[int, Query(ge=1, le=100)]


def canonical_hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def visible_ids(actor):
    return [int(item["resource_id"]) for item in actor.resource_access if item["resource_type"] == "agent"
        and item["action"] == "view" and item["environment"] == actor.environment]


async def definition(db, agent_id, *, lock_version=None):
    statement = sa.select(agent).where(common_filter(agent), agent.c.id == agent_id)
    row = (await db.execute(statement.with_for_update() if lock_version is not None else statement)).mappings().one_or_none()
    if row is None:
        raise AppError(404, "agent_missing", "Agent不存在")
    if lock_version is not None and row["lock_version"] != lock_version:
        raise AppError(409, "agent_changed", "草稿已变化，请刷新后重试")
    return row


async def record_audit(db, request, actor, agent_id, action, before, after, version_id=0):
    await db.execute(agent_audit.insert().values(id=identifier(), agent_id=agent_id, version_id=version_id,
        actor_user_id=int(actor.id), action=action, request_id=get_request_context(request).request_id,
        before_summary=before, after_summary=after, result=1, **author(actor)))


def summary(row):
    return dict(id=str(row["id"]), code=row["code"], name=row["name"], description=row["description"] or "",
        status=row["status"], lock_version=row["lock_version"], published_version_id=str(row["published_version_id"]),
        updated_at=iso_date(row["modify_date"]))


@router.get("", summary="按对象查看授权过滤后分页列出Agent")
async def listing(actor: Employee, db: Database, request: Request, page: Page = 1, page_size: PageSize = 10,
    mode: str = Query("", pattern="^(single|team|flow|graph)?$"),
    name: Annotated[str, Query(max_length=100)] = "", status: Annotated[int | None, Query(ge=0, le=2)] = None):
    require_capability(actor, "agent:read")
    conditions = [common_filter(agent), sa.true() if actor.admin or capable(actor, "agent:edit") else agent.c.id.in_(visible_ids(actor))]
    if name.strip():
        conditions.append(agent.c.name.startswith(name.strip(), autoescape=True))
    if mode:
        conditions.append(sa.func.coalesce(agent.c.draft["coordination"]["mode"].as_string(), "single") == mode)
    if status is not None:
        conditions.append(agent.c.status == status)
    total = await db.scalar(sa.select(sa.func.count()).select_from(agent).where(*conditions))
    published = sa.select(agent_version.c.version_no).where(common_filter(agent_version),
        agent_version.c.id == agent.c.published_version_id, agent_version.c.agent_id == agent.c.id).scalar_subquery()
    rows = (await db.execute(sa.select(agent, published.label("version_no")).where(*conditions).order_by(agent.c.id.desc())
        .offset((page - 1) * page_size).limit(page_size))).mappings().all()
    model_ids = {str((row["draft"] or {}).get("model_product_id", "0")) for row in rows} - {"0"}
    allowed = model_ids.intersection(map(str, await reference_model_ids(db, actor))) if model_ids else set()
    names = {str(ident): name for ident, name in (await db.execute(sa.select(model_product.c.id, model_product.c.name)
        .where(common_filter(model_product), model_product.c.status == 1, model_product.c.id.in_(list(map(int, allowed))))))} if allowed else {}
    return dict(items=[dict(**summary(row), model_name=names.get(str((row["draft"] or {}).get("model_product_id"))), mode=((row["draft"] or {}).get("coordination") or {}).get("mode", "single"),
        version_no=row["version_no"]) for row in rows], total=total, page=page, page_size=page_size,
        sandbox_enabled=request.app.state.settings.agent_sandbox_enabled)


@router.get("/registration-options", summary="创建者读取本人创建记录的登记凭据，不返回草稿或版本")
async def registration_options(actor: Employee, db: Database, page: Page = 1):
    require_capability(actor, "agent:create")
    conditions = [common_filter(agent), agent.c.create_user_id == int(actor.id)]
    total = await db.scalar(sa.select(sa.func.count()).select_from(agent).where(*conditions))
    rows = (await db.execute(sa.select(agent.c.id, agent.c.code, agent.c.name).where(*conditions)
        .order_by(agent.c.id.desc()).offset((page - 1) * 10).limit(10))).mappings().all()
    return dict(items=[dict(id=str(row["id"]), code=row["code"], name=row["name"]) for row in rows],
        total=total, page=page, page_size=10)


@router.get("/options", summary="读取候选版本允许引用的模型、Skill版本和只读工具")
async def options(actor: Employee, db: Database, request: Request):
    if not capable(actor, "agent:create"):
        require_capability(actor, "agent:edit")
    return await _choices(actor, db, request)


async def _choices(actor, db, request, draft=None):
    models = (await db.execute(sa.select(model_product.c.id, model_product.c.name).where(
        common_filter(model_product), model_product.c.status == 1))).mappings().all()
    skills = []
    if capable(actor, "skill:read"):
        versions = (skill.c.published_version_id == skill_version.c.id if draft is None
                    else skill_version.c.id.in_([int(i) for i in draft["skill_version_ids"]]))
        skills = (await db.execute(sa.select(skill_version.c.id, skill.c.name, skill_version.c.version)
            .select_from(skill.join(skill_version, skill_version.c.skill_id == skill.c.id))
            .where(common_filter(skill), common_filter(skill_version), skill.c.status == 1,
                   visible_to(actor), versions))).mappings().all()
    from blm_ai_platform.mcp_gateway.business_api import active_api_tools
    tools = [tool for tool in await active_api_tools(db, request.app.state.settings) if capable(actor, "tool:" + tool.name + ":call")]
    from blm_ai_platform.platform_gateway.agent_coordination import member_options
    members = await member_options(db, actor)
    model_ids = await reference_model_ids(db, actor)
    if draft is not None:
        config = draft.get("coordination") or {}
        nodes = (config.get("workflow") or {}).get("nodes", [])
        model_ids = set(model_ids) & ({draft["model_product_id"]} | {n["target"] for n in nodes if n["kind"] == "model"})
        member_ids = {n["agent_id"] for n in config.get("nodes", [])}
        member_ids.update(n["target"] for n in nodes if n["kind"] == "agent")
        members = [dict(id=m["id"], name=m["name"], version=m["version"]) for m in members if m["id"] in member_ids]
        tools = [t for t in tools if t.name in draft["tools"] and t.title and t.title != t.name]
    return dict(members=members, default_limits=AgentLimits.model_validate(request.app.state.settings.agent_default_limits).model_dump(), models=[dict(id=str(row["id"]), name=row["name"]) for row in models
        if str(row["id"]) in model_ids],
        skills=[dict(id=str(row["id"]), name=row["name"], version=row["version"]) for row in skills],
        tools=[dict(name=tool.name, title=tool.title or tool.name) for tool in tools])


@router.post("/workflow-debug", summary="使用输入样例检查节点参数和分支，不调用模型或工具")
async def workflow_debug(body: WorkflowDebug, actor: Employee):
    if not capable(actor, "agent:create"):
        require_capability(actor, "agent:edit")
    from blm_ai_platform.platform_gateway.agent_workflow import simulate
    return simulate(body)


@router.post("/preview", summary="预检未保存的只读配置，不提交任务或调用模型")
async def preview(body: AgentPreview, actor: Employee, db: Database, request: Request):
    if int(body.id) >= 2**63:
        raise AppError(422, "agent_id_invalid", "Agent ID 超出范围")
    if body.id == "0":
        require_capability(actor, "agent:create")
    else:
        require_capability(actor, "agent:edit")
        require_resource(actor, "agent", body.id, "edit")
        await definition(db, int(body.id))
    value = await artifact(db, actor, request, body.model_dump())
    config = value.get("coordination", {})
    steps = ["输入"]
    if config.get("mode") == "graph":
        labels = {n["id"]: n["title"] for n in config["workflow"]["nodes"]}
        return dict(steps=steps + [" / ".join(labels[key] for key in layer) for layer in config["layers"]] + ["输出"])
    if config.get("mode") == "team":
        steps += ["自动规划", "可选成员：" + "、".join(n["name"] for n in config["nodes"])]
    elif config.get("mode") == "flow":
        steps += [("包含“" + n["when_contains"] + "”时执行 " if n["when_contains"] else "") + n["name"]
            for n in config["nodes"]]
    else:
        steps += ["模型推理", f"可用只读工具 {len(value['tools'])} 个"]
    if config.get("review"):
        steps.append("证据复核")
    return dict(steps=steps + ["汇总回答"])


@router.post("", status_code=201, summary="创建并保存草稿，使用角色授权")
async def create(body: AgentCreate, actor: Employee, db: Database, request: Request):
    require_capability(actor, "agent:create")
    ident = identifier()
    draft = body.draft.model_dump()
    await db.execute(agent.insert().values(id=ident, **body.model_dump(exclude={"draft"}), draft=draft, **author(actor)))
    await record_audit(db, request, actor, ident, "agent:create", None,
        dict(code=body.code, lock_version=0, draft_hash=canonical_hash(draft)))
    await db.commit()
    return dict(id=str(ident), lock_version=0)


@router.get("/chat-options", summary="仅列出本人可查看并运行的已发布 Agent")
async def chat_options(actor: Employee, db: Database, request: Request, page: Page = 1,
                       name: str = Query("", max_length=100)):
    require_capability(actor, "agent:read")
    require_capability(actor, "agent:run")
    if not request.app.state.settings.agent_runtime_enabled:
        return dict(items=[], total=0)
    a, v = agent.c, agent_version.c
    source = agent.join(agent_version, sa.and_(a.published_version_id == v.id, v.agent_id == a.id))
    # 使用字符串匹配快照内的雪花 ID，避免 JSON 数值比较损失精度。
    source = source.join(model_product, sa.and_(
        sa.cast(model_product.c.id, sa.String(20)) == v.artifact["model"]["product_id"].as_string(),
        sa.cast(model_product.c.published_route_id, sa.String(20)) == v.artifact["model"]["route_id"].as_string()))
    conditions = [common_filter(agent), common_filter(agent_version), a.status == 1,
                  common_filter(model_product), model_product.c.status == 1]
    if not actor.admin:
        runnable = [int(scope["resource_id"]) for scope in actor.resource_access if scope["resource_type"] == "agent"
                    and scope["action"] == "run" and scope["environment"] == actor.environment]
        conditions.extend([a.id.in_(visible_ids(actor)), a.id.in_(runnable)])
    if name.strip():
        conditions.append(sa.or_(a.name.contains(name.strip(), autoescape=True), a.code.contains(name.strip(), autoescape=True)))
    total = await db.scalar(sa.select(sa.func.count()).select_from(source).where(*conditions))
    rows = (await db.execute(sa.select(a.id, a.code, a.name, v.version_no, v.artifact["description"].as_string(),
        v.artifact["coordination"]["mode"].as_string()).select_from(source).where(*conditions)
        .order_by(a.name, a.id).offset((page-1)*10).limit(10)))
    return dict(items=[dict(id=str(ident), code=code, name=title, version_no=number, description=description or "",
                            mode=mode or "single") for ident, code, title, number, description, mode in rows], total=total)


@router.get("/impacts", summary="核对已发布 Agent 的直接和成员依赖")
async def impacts(actor: Employee, db: Database, request: Request, page: Page = 1,
                  search: str = Query("", max_length=100), changed_only: bool = True):
    require_capability(actor, "agent:read")
    require_capability(actor, "agent:edit")
    from blm_ai_platform.platform_gateway.agent_impacts import publication_impacts
    return await publication_impacts(db, actor, request.app.state.settings, page, search.strip(), changed_only)


@router.get("/catalog", summary="按对象授权分页查询版本和评测记录")
async def catalog(actor: Employee, db: Database, page: Page = 1, reports: bool = False,
    agent_id: int | None = Query(None, gt=0, le=2**63-1), name: str = Query("", max_length=100),
    version_id: int | None = Query(None, gt=0, le=2**63-1), version_no: int | None = Query(None, gt=0, le=2147483647),
    report_id: int | None = Query(None, gt=0, le=2**63-1), status: int | None = Query(None, ge=0, le=4),
    release: int | None = Query(None, ge=0, le=2)):
    from blm_ai_platform.platform_gateway.agent_releases import catalog_page
    require_capability(actor, "agent:read")
    return await catalog_page(actor, db, page, reports, agent_id, name, version_id, version_no, report_id, status, release)


@router.get("/tasks", summary="跨 Agent 查询本人正式任务")
async def task_list(actor: Employee, db: Database, page: Page = 1, name: str = Query("", max_length=100),
    run_id: int | None = Query(None, gt=0, le=2**63-1), status: int | None = Query(None, ge=1, le=8),
    start: datetime | None = None, end: datetime | None = None, agent_id: int | None = Query(None, gt=0, le=2**63-1)):
    from blm_ai_platform.platform_gateway.agent_tasks import task_page
    require_capability(actor, "agent:read")
    if any(t and not t.tzinfo for t in (start, end)) or (start and end and start > end):
        raise AppError(422, "invalid_task_period", "请检查任务创建时间范围和时区")
    return await task_page(db, actor, page, name.strip(), run_id, status,
        start and start.astimezone(UTC).replace(tzinfo=None), end and end.astimezone(UTC).replace(tzinfo=None), agent_id)


@router.get("/{agent_id}", summary="读取获准Agent草稿，不授予运行权限")
async def detail(agent_id: PathId, actor: Employee, db: Database, request: Request, references: bool = False):
    require_capability(actor, "agent:read")
    require_resource(actor, "agent", agent_id, "view")
    row = await definition(db, agent_id)
    result = dict(**summary(row), draft=row["draft"])
    if references and row["draft"]:
        result["references"] = await _choices(actor, db, request, row["draft"])
    return result


@router.put("/{agent_id}/draft", summary="按乐观锁修改草稿，不改变候选内容")
async def edit(agent_id: PathId, body: AgentEdit, actor: Employee, db: Database, request: Request):
    require_capability(actor, "agent:edit")
    require_resource(actor, "agent", agent_id, "edit")
    row = await definition(db, agent_id, lock_version=body.lock_version)
    draft = body.draft.model_dump()
    await db.execute(agent.update().where(common_filter(agent), agent.c.id == agent_id,
        agent.c.lock_version == body.lock_version).values(name=body.name, description=body.description,
            draft=draft, **modification(actor)))
    await record_audit(db, request, actor, agent_id, "agent:edit",
        dict(name=row["name"], lock_version=body.lock_version, draft_hash=canonical_hash(row["draft"]),
            description_hash=canonical_hash(row["description"])),
        dict(name=body.name, lock_version=body.lock_version + 1, draft_hash=canonical_hash(draft),
            description_hash=canonical_hash(body.description)))
    await db.commit()
    return dict(lock_version=body.lock_version + 1)


@router.post("/{agent_id}/delete", summary="删除未发布或已停用的Agent，保留历史版本与任务记录")
async def delete_agent(agent_id: PathId, body: AgentDelete, actor: Employee, db: Database, request: Request):
    require_capability(actor, "agent:edit")
    require_resource(actor, "agent", agent_id, "edit")
    row = await definition(db, agent_id, lock_version=body.lock_version)
    if row["status"] == 1:
        raise AppError(409, "agent_delete_published", "请先停用已发布的Agent")
    active = await db.scalar(sa.select(agent_run.c.id).where(common_filter(agent_run),
        agent_run.c.agent_id == agent_id, agent_run.c.status.not_in((3, 4, 5))).limit(1).with_for_update(read=True))
    if active is not None:
        raise AppError(409, "agent_delete_active_run", "Agent仍有未结束的任务，请先处理任务")
    await db.execute(agent.update().where(common_filter(agent), agent.c.id == agent_id)
        .values(is_deleted=1, **modification(actor)))
    await record_audit(db, request, actor, agent_id, "agent:delete", dict(status=row["status"]), dict(logical_delete=True))
    await db.commit()
    return dict(status="deleted")


async def artifact(db, actor, request, row):
    draft = AgentDraft.model_validate(row["draft"])
    defaults = AgentLimits.model_validate(request.app.state.settings.agent_default_limits).model_dump()
    overrides = draft.limits.model_dump(exclude_none=True)
    if overrides.get("currency", defaults["currency"]) != defaults["currency"]:
        defaults["max_cost"] = None
    try:
        limits = AgentLimits.model_validate({**defaults, **overrides}).model_dump()
    except ValidationError as error:
        raise AppError(422, "agent_limits_inconsistent", "任务限额与平台策略冲突，请检查高级运行限制") from error
    if not draft.instructions.strip() or draft.model_product_id == "0" or any(
        limits[key] is None for key in ("max_tokens", "max_cost", "run_timeout_seconds", "node_timeout_seconds", "approval_ttl_seconds")):
        raise AppError(422, "agent_candidate_incomplete", "请填写任务说明、模型以及token、金额、任务/节点时限和审批有效期")
    if draft.model_product_id not in await reference_model_ids(db, actor):
        raise AppError(403, "resource_access_denied", "当前角色未授权此模型")
    product = (await db.execute(sa.select(model_product).where(common_filter(model_product),
        model_product.c.id == int(draft.model_product_id)).with_for_update())).mappings().one_or_none()
    if product is None:
        raise AppError(409, "agent_model_unavailable", "引用的模型不存在")
    route = await available_route(db, product, product["published_route_id"])
    model = {key: route[key] for key in ("provider_code", "model_code", "base_url", "data_policy", "system_prompt", "fallback_snapshot")}
    # 归一化内部BIGINT，避免快照经浏览器展示时丢失精度。
    if model["fallback_snapshot"]:
        model["fallback_snapshot"] = {key: str(value) if key in {"id", "provider_id", "resource_id"} else value
            for key, value in model["fallback_snapshot"].items()}
    model.update(product_id=str(product["id"]), route_id=str(route["id"]), route_version=route["version"],
        resource_id=str(route["resource_id"]), provider_id=str(route["provider_id"]))
    skills = []
    if draft.skill_version_ids:
        require_capability(actor, "skill:read")
        versions = (await db.execute(sa.select(skill_version.c.id, skill_version.c.snapshot)
            .select_from(skill_version.join(skill, skill.c.id == skill_version.c.skill_id)).where(
                common_filter(skill), common_filter(skill_version), skill.c.status == 1, visible_to(actor),
                skill.c.published_version_id == skill_version.c.id,
                skill_version.c.id.in_([int(value) for value in draft.skill_version_ids])).with_for_update(read=True))).mappings().all()
        if len(versions) != len(draft.skill_version_ids):
            raise AppError(409, "agent_skill_unavailable", "引用的Skill已停用或发布版本已变化")
        skills = [row["snapshot"] for row in sorted(versions, key=lambda item: item["id"])]
    from blm_ai_platform.mcp_gateway.business_api import active_api_tools
    tools = {tool.name: tool for tool in await active_api_tools(db, request.app.state.settings)}
    contracts = []
    for name in sorted(draft.tools):
        require_capability(actor, "tool:" + name + ":call")
        if name not in tools:
            raise AppError(409, "agent_tool_unavailable", "引用的只读工具已不可用")
        contract = tools[name].model_dump(mode="json")
        contracts.append(dict(name=name, contract=contract, contract_hash=canonical_hash(contract)))
    from blm_ai_platform.platform_gateway.agent_coordination import freeze
    coordination = await freeze(db, actor, row["id"], draft.coordination, model, contracts, limits)
    from blm_ai_platform.platform_gateway.agent_policy import workflow_models
    workflow_models(dict(model=model, **coordination))
    return dict(**coordination, schema_version=1, name=row["name"], description=row["description"] or "",
        instructions=draft.instructions, graph=dict(template=draft.template, contract_version=1,
            nodes=["model", "readonly_tools", "summarize"],
            edges=[["model", "readonly_tools", "tool_calls"], ["readonly_tools", "model", "tool_results"],
                ["model", "summarize", "answer_or_limit"], ["summarize", "END", "completed"]],
            writes_enabled=False), model=model,
        skills=skills, tools=contracts, limits=limits, approval_policy=dict(mode="deny_writes", version=1),
        input_schema=dict(type="object", required=["request"], additionalProperties=False,
            properties=dict(request=dict(type="string", minLength=1, maxLength=8000))),
        output_schema=dict(type="object", required=["answer"], additionalProperties=False,
            properties=dict(answer=dict(type="string"))))


@router.post("/{agent_id}/versions", status_code=201, summary="固化候选产物，候选不能直接发布或运行")
async def candidate(agent_id: PathId, body: AgentCandidate, actor: Employee, db: Database, request: Request):
    require_capability(actor, "agent:edit")
    require_resource(actor, "agent", agent_id, "edit")
    row = await definition(db, agent_id, lock_version=body.draft_lock_version)
    snapshot = await artifact(db, actor, request, row)
    digest = canonical_hash(snapshot)
    existing = (await db.execute(sa.select(agent_version).where(common_filter(agent_version),
        agent_version.c.agent_id == agent_id, agent_version.c.artifact_hash == digest)
        .order_by(agent_version.c.id.desc()).limit(1))).mappings().one_or_none()
    if existing:
        await db.commit()
        return dict(id=str(existing["id"]), version_no=existing["version_no"], artifact_hash=digest,
            lock_version=body.draft_lock_version, reused=True)
    number = (await db.scalar(sa.select(sa.func.max(agent_version.c.version_no)).where(
        common_filter(agent_version), agent_version.c.agent_id == agent_id)) or 0) + 1
    ident = identifier()
    await db.execute(agent_version.insert().values(id=ident, agent_id=agent_id, version_no=number,
        artifact=snapshot, artifact_hash=digest, schema_version=1, gate_policy_version=0, **author(actor)))
    # 消耗草稿锁版本，使重复提交同一候选请求返回冲突。
    await db.execute(agent.update().where(agent.c.id == agent_id).values(**modification(actor)))
    await record_audit(db, request, actor, agent_id, "agent:candidate", None,
        dict(version_no=number, artifact_hash=digest, draft_lock_version=body.draft_lock_version), ident)
    await db.commit()
    return dict(id=str(ident), version_no=number, artifact_hash=digest, lock_version=body.draft_lock_version + 1)


@router.get("/{agent_id}/versions", summary="分页读取不可变候选摘要")
async def versions(agent_id: PathId, actor: Employee, db: Database, page: Page = 1, page_size: PageSize = 10):
    require_capability(actor, "agent:read")
    require_resource(actor, "agent", agent_id, "view")
    await definition(db, agent_id)
    conditions = [common_filter(agent_version), agent_version.c.agent_id == agent_id]
    total = await db.scalar(sa.select(sa.func.count()).select_from(agent_version).where(*conditions))
    rows = (await db.execute(sa.select(agent_version.c.id, agent_version.c.version_no, agent_version.c.artifact_hash,
        agent_version.c.schema_version, agent_version.c.gate_policy_version, agent_version.c.create_date)
        .where(*conditions).order_by(agent_version.c.version_no.desc()).offset((page - 1) * page_size).limit(page_size))).mappings().all()
    return dict(items=[dict(id=str(row["id"]), version_no=row["version_no"], artifact_hash=row["artifact_hash"],
        schema_version=row["schema_version"], gate_policy_version=str(row["gate_policy_version"]),
        created_at=iso_date(row["create_date"])) for row in rows], total=total, page=page, page_size=page_size)


@router.get("/{agent_id}/versions/{version_id}", summary="读取指定候选产物，不接受客户端替换摘要")
async def version_detail(agent_id: PathId, version_id: PathId, actor: Employee, db: Database):
    require_capability(actor, "agent:read")
    require_resource(actor, "agent", agent_id, "view")
    await definition(db, agent_id)
    row = (await db.execute(sa.select(agent_version).where(common_filter(agent_version),
        agent_version.c.agent_id == agent_id, agent_version.c.id == version_id))).mappings().one_or_none()
    if row is None:
        raise AppError(404, "agent_version_missing", "候选版本不存在")
    return dict(id=str(row["id"]), artifact=row["artifact"], artifact_hash=row["artifact_hash"])


@router.get("/{agent_id}/audits", summary="按对象和日志范围分页读取管理审计摘要")
async def audits(agent_id: PathId, actor: Employee, db: Database, page: Page = 1):
    require_capability(actor, "agent:read")
    require_resource(actor, "agent", agent_id, "view")
    await definition(db, agent_id)
    conditions = [common_filter(agent_audit), agent_audit.c.agent_id == agent_id]
    # 日志跨人读取仍沿用显式日志数据范围；SQL过滤必须先于计数和分页。
    users = {int(actor.id)}
    for scope in actor.log_access if capable(actor, "log:metadata:read") else []:
        if scope["data_kind"] != "metadata":
            continue
        users.update(scope.get("users", []))
    # 管理审计未存部门快照，不根据当前部门推测历史归属。
    if "*" not in users:
        conditions.append(agent_audit.c.actor_user_id.in_([int(value) for value in users]))
    total = await db.scalar(sa.select(sa.func.count()).select_from(agent_audit).where(*conditions))
    rows = (await db.execute(sa.select(agent_audit).where(*conditions).order_by(
        agent_audit.c.create_date.desc(), agent_audit.c.id.desc()).offset((page - 1) * 10).limit(10))).mappings().all()
    return dict(items=[dict(id=str(row["id"]), action=row["action"], actor=row["create_user_name"],
        version_id=str(row["version_id"]), request_id=row["request_id"], before=row["before_summary"],
        after=row["after_summary"], created_at=iso_date(row["create_date"])) for row in rows],
        total=total, page=page, page_size=10)


async def reference_model_ids(db, actor):
    if actor.admin:
        return {str(v) for v in await db.scalars(sa.select(model_product.c.id).where(
            common_filter(model_product), model_product.c.status == 1))}
    explicit = {item["resource_id"] for item in actor.resource_access if item["resource_type"] == "model"
        and item["action"] == "invoke" and item["environment"] == actor.environment}
    return explicit
