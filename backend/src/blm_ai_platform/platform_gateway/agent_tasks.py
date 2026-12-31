"""正式Agent任务、事件、成本及可观测性入口"""

import asyncio
import json
from decimal import Decimal

from fastapi import APIRouter, Depends, Request, Query
from fastapi.responses import StreamingResponse
from pydantic import Field, model_validator
import sqlalchemy as sa

from blm_ai_platform.platform_gateway.access import Database, Employee, Page, PathId, common_filter, iso_date
from blm_ai_platform.platform_gateway.admin import require_browser_principal
from blm_ai_platform.platform_gateway.agent_delivery_models import operation
from blm_ai_platform.platform_gateway.agent_runtime_models import agent_event, agent_run
from blm_ai_platform.platform_gateway.agent_schemas import AgentSchema
from blm_ai_platform.platform_gateway.agent_models import agent, agent_version
from blm_ai_platform.platform_gateway.agents import definition, enabled, visible_ids
from blm_ai_platform.platform_gateway.invocation_models import usage_attempt
from blm_ai_platform.shared.db.schema import BUSINESS_TOOL_CONFIG_REVISIONS
from blm_ai_platform.shared.authorization import require_capability, require_resource
from blm_ai_platform.shared.browser_auth import protect_browser_request
from blm_ai_platform.shared.context import get_request_context
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.workers.agent_store import RunStore

router = APIRouter(prefix="/api/v1/agents/{agent_id}/runs", tags=["agent-tasks"],
    dependencies=[Depends(protect_browser_request), Depends(enabled)])
chat_router = APIRouter(prefix="/api/v1/chat/conversations/{conversation_id}/agent-runs", tags=["agent-tasks"],
    dependencies=[Depends(protect_browser_request), Depends(enabled)])
STATES = {1: "queued", 2: "running", 3: "succeeded", 4: "failed", 5: "cancelled",
    6: "waiting_approval", 7: "waiting_external", 8: "reconciling"}


class TaskInput(AgentSchema):
    request_key: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    request: str = Field(min_length=1, max_length=8000)
    version_no: int | None = Field(default=None, ge=1)
    request_mode: str = Field(default="agent", pattern="^(auto|agent)$")
    parent_run_id: str = Field(default="", pattern=r"^(?:[1-9][0-9]{0,18})?$")
    routing_attempt: str = Field(default="", pattern=r"^(?:[1-9][0-9]{0,18})?$")
    conversation_id: str = Field(default="0", pattern=r"^(0|[1-9][0-9]{0,18})$")

    @model_validator(mode="after")
    def meaningful_input(self):
        if not self.request.strip() or int(self.conversation_id) >= 2**63:
            raise ValueError("任务输入不能为空白，会话ID须在有效范围内")
        return self


async def access(request, db, actor, agent_id, *, execute=False):
    require_capability(actor, "agent:read")
    require_resource(actor, "agent", agent_id, "view")
    if execute:
        if not request.app.state.settings.agent_runtime_enabled:
            raise AppError(503, "agent_runtime_disabled", "正式Agent任务尚未启用")
        require_capability(actor, "agent:run")
        require_resource(actor, "agent", agent_id, "run")
    if await db.scalar(sa.text("SELECT version_num FROM alembic_version")) not in {"20261228_0032", "20261229_0033", "20261230_0034", *BUSINESS_TOOL_CONFIG_REVISIONS}:
        raise AppError(503, "agent_delivery_migration_required", "正式Agent需完成0032迁移与授权")
    return await definition(db, agent_id)


def owned(actor, agent_id):
    return sa.and_(common_filter(agent_run), agent_run.c.agent_id == agent_id,
        agent_run.c.initiator_user_id == int(actor.id), agent_run.c.run_mode == 1)


def summary(row):
    return dict(id=str(row["id"]), agent_id=str(row["agent_id"]), version_id=str(row["agent_version_id"]),
        status=STATES[row["status"]], error_code=row["error_code"], cancel_requested=bool(row["cancel_requested"]),
        created_at=iso_date(row["create_date"]), deadline_at=iso_date(row["deadline_at"]),
        conversation_id=str(row.get("conversation_id") or 0),
        parent_run_id=(row["input"] or {}).get("parent_run_id", ""),
        request_mode=(row["input"] or {}).get("request_mode", "agent"),
        event_sequence=row["event_sequence"], trace_id=row["trace_id"], source=row["source"])


@router.post("", status_code=201, summary="提交当前发布版本；固化当前用户、部门、追踪及可选私有会话")
async def submit(agent_id: PathId, body: TaskInput, actor: Employee, db: Database, request: Request):
    row = await access(request, db, actor, agent_id, execute=True)
    previous = (await db.execute(sa.select(agent_run).where(common_filter(agent_run),
        agent_run.c.initiator_user_id == int(actor.id), agent_run.c.request_key == body.request_key))).mappings().one_or_none()
    if body.parent_run_id and body.conversation_id == "0":
        raise AppError(422, "missing_conversation", "追问需要会话")
    payload = dict(request=body.request)
    if body.parent_run_id:
        payload["parent_run_id"] = body.parent_run_id
    if body.request_mode == "auto":
        payload["request_mode"] = "auto"
    if body.routing_attempt:
        payload["routing_attempt"] = body.routing_attempt
    if previous:
        if (previous["agent_id"] != agent_id or previous["run_mode"] != 1 or {k:v for k,v in previous["input"].items() if k != "context_sequence"} != payload
            or previous["conversation_id"] != int(body.conversation_id)):
            raise AppError(409, "agent_request_key_conflict", "请求号已绑定不同任务参数")
        return dict(id=str(previous["id"]), replayed=True)
    if row["status"] != 1 or not row["published_version_id"]:
        raise AppError(409, "agent_not_published", "正式任务只能使用当前已发布版本")
    from blm_ai_platform.platform_gateway.agent_coordination import resolve_members
    from blm_ai_platform.platform_gateway.agent_models import agent_version
    artifact, number = (await db.execute(sa.select(agent_version.c.artifact, agent_version.c.version_no)
        .where(common_filter(agent_version), agent_version.c.id == row["published_version_id"],
               agent_version.c.agent_id == agent_id))).one()
    if body.version_no and body.version_no != number:
        raise AppError(409, "agent_version_changed", "Agent 版本已切换，请重新选择")
    if artifact:
        from blm_ai_platform.platform_gateway.agent_policy import workflow_models
        from .access_models import model_product
        for product_id, route_id in workflow_models(artifact).items():
            require_resource(actor, "model", product_id, "invoke")
            if body.conversation_id != "0" and not await db.scalar(sa.select(model_product.c.id).where(
                    common_filter(model_product), model_product.c.id == int(product_id), model_product.c.status == 1,
                    model_product.c.published_route_id == int(route_id))):
                raise AppError(409, "agent_model_changed", "模型路由已变化，请先重新评测并发布 Agent")
        await resolve_members(db, actor, artifact.get("coordination", {}).get("nodes"))
    if body.conversation_id != "0":
        from blm_ai_platform.platform_gateway.chat import require_conversation
        chat = await require_conversation(db, actor, int(body.conversation_id))
        if body.parent_run_id:
            from .chat_modes import prior_task
            await prior_task(db, actor, chat["id"], body.parent_run_id, agent_id, row["published_version_id"])
        elif chat["next_sequence"] > 1:
            payload["context_sequence"] = chat["next_sequence"]
    context = get_request_context(request)
    await db.rollback()
    return await RunStore(request.app.state.storage.session_factory, run_mode=1).submit_sandbox(
        agent_id=agent_id, version_id=row["published_version_id"], initiator_user_id=int(actor.id),
        department_id=int(actor.department_id), request_key=body.request_key, request=body.request,
        _formal=True, trace_id=context.trace_id, request_id=context.request_id,
        conversation_id=int(body.conversation_id), chat_input=payload)


async def task_page(db, actor, page, name, run_id, status, start, end, agent_id=None):
    # 与单条任务详情相同，管理员也只能读取本人发起的正式任务。
    conditions = [common_filter(agent_run), common_filter(agent), common_filter(agent_version),
        agent_run.c.initiator_user_id == int(actor.id), agent_run.c.run_mode == 1]
    if not actor.admin:
        conditions.append(agent_run.c.agent_id.in_(visible_ids(actor)))
    if agent_id:
        conditions.append(agent_run.c.agent_id == agent_id)
    if name:
        conditions.append(agent.c.name.contains(name, autoescape=True))
    if run_id:
        conditions.append(agent_run.c.id == run_id)
    if status:
        conditions.append(agent_run.c.status == status)
    if start:
        conditions.append(agent_run.c.create_date >= start)
    if end:
        conditions.append(agent_run.c.create_date <= end)
    source = agent_run.join(agent, agent.c.id == agent_run.c.agent_id).join(agent_version,
        sa.and_(agent_version.c.id == agent_run.c.agent_version_id, agent_version.c.agent_id == agent.c.id))
    total = await db.scalar(sa.select(sa.func.count()).select_from(source).where(*conditions))
    rows = (await db.execute(sa.select(agent_run, agent.c.name.label("agent_name"), agent_version.c.version_no)
        .select_from(source).where(*conditions).order_by(agent_run.c.create_date.desc(), agent_run.c.id.desc())
        .offset((page - 1) * 10).limit(10))).mappings().all()
    costs = {}
    if rows:
        amounts = await db.execute(sa.select(operation.c.run_id, usage_attempt.c.currency,
            sa.func.sum(usage_attempt.c.cost_amount), sa.func.sum(sa.case((usage_attempt.c.status == 1, 1), else_=0)))
            .join_from(operation, usage_attempt, usage_attempt.c.id == operation.c.attempt_id)
            .where(common_filter(operation), common_filter(usage_attempt), operation.c.run_id.in_([r["id"] for r in rows]))
            .group_by(operation.c.run_id, usage_attempt.c.currency))
        for ident, currency, amount, pending in amounts:
            costs.setdefault(ident, []).append(dict(currency=currency, amount=str(amount or 0), pending=bool(pending)))
    return dict(total=total, page=page, items=[dict(**summary(row), agent_name=row["agent_name"], request=(row["input"] or {}).get("request", "")[:120],
        version_no=row["version_no"], initiator=actor.display_name, costs=costs.get(row["id"], []),
        duration_seconds=max(0, int((row["modify_date"] - row["create_date"]).total_seconds()))
            if row["status"] in (3, 4, 5) else None) for row in rows])


@router.get("", summary="本人正式任务分页；不因管理员身份扩大范围")
async def listing(agent_id: PathId, actor: Employee, db: Database, request: Request, page: Page = 1,
    status: int | None = Query(default=None, ge=1, le=8)):
    await access(request, db, actor, agent_id)
    conditions = owned(actor, agent_id)
    if status is not None:
        conditions = sa.and_(conditions, agent_run.c.status == status)
    total = await db.scalar(sa.select(sa.func.count()).select_from(agent_run).where(conditions))
    rows = (await db.execute(sa.select(agent_run).where(conditions).order_by(agent_run.c.create_date.desc(),
        agent_run.c.id.desc()).offset((page - 1) * 10).limit(10))).mappings().all()
    return dict(items=[summary(row) for row in rows], total=total, page=page)


@chat_router.get("", summary="当前私有会话的本人Agent任务卡；权限撤销后不返回旧结果")
async def conversation_tasks(conversation_id: PathId, actor: Employee, db: Database, request: Request, page: Page = 1):
    from blm_ai_platform.platform_gateway.chat import require_conversation
    await require_conversation(db, actor, conversation_id)
    require_capability(actor, "agent:read")
    visible = {int(scope["resource_id"]) for scope in actor.resource_access
        if scope["resource_type"] == "agent" and scope["action"] == "view" and scope["environment"] == actor.environment}
    if not visible and not actor.admin:
        return dict(items=[], total=0)
    conditions = sa.and_(common_filter(agent_run), agent_run.c.run_mode == 1,
        agent_run.c.conversation_id == conversation_id, agent_run.c.initiator_user_id == int(actor.id),
        sa.true() if actor.admin else agent_run.c.agent_id.in_(visible))
    total = await db.scalar(sa.select(sa.func.count()).select_from(agent_run).where(conditions))
    rows = (await db.execute(sa.select(agent_run).where(conditions).order_by(agent_run.c.create_date.desc(),
        agent_run.c.id.desc()).offset((page - 1) * 10).limit(10))).mappings().all()
    names = {}
    if rows:
        versions = await db.execute(sa.select(agent_version.c.id, agent_version.c.version_no, agent_version.c.artifact["name"].as_string())
            .where(common_filter(agent_version), agent_version.c.id.in_([row["agent_version_id"] for row in rows])))
        names = {ident: dict(agent_name=name, version_no=number) for ident, number, name in versions}
    return dict(items=[dict(**await snapshot(db, actor, row["agent_id"], row["id"]),
        **names.get(row["agent_version_id"], {})) for row in rows], total=total)


async def snapshot(db, actor, agent_id, run_id):
    row = (await db.execute(sa.select(agent_run).where(owned(actor, agent_id), agent_run.c.id == run_id))).mappings().one_or_none()
    if not row:
        raise AppError(404, "agent_run_missing", "任务不存在或不可见")
    events = (await db.execute(sa.select(agent_event).where(common_filter(agent_event), agent_event.c.run_id == run_id,
        agent_event.c.sequence <= row["event_sequence"]).order_by(agent_event.c.sequence.desc()).limit(100))).mappings().all()
    operations = (await db.execute(sa.select(operation).where(common_filter(operation),
        operation.c.run_id == run_id).order_by(operation.c.create_date, operation.c.id))).mappings().all()
    # 时间戳精度不足以区分同秒步骤，展示顺序取固定图轮次和工具序号
    operations = sorted(operations, key=lambda item: (int(item["operation_key"].split(":")[1]),
        {"model": 0, "tool": 1, "round": 2}[item["kind"]], int(item["operation_key"].split(":")[-1])))
    attempts = (await db.execute(sa.select(usage_attempt).join(operation, operation.c.attempt_id == usage_attempt.c.id)
        .where(common_filter(usage_attempt), operation.c.run_id == run_id, operation.c.tenant_id == 0))).mappings().all()
    stages = {item["operation_key"].split(":")[1]: (item["output"] or {}).get("stage", "")
        for item in operations if item["kind"] == "model"}
    completed = [item for item in operations if item["kind"] == "round" and item["status"] == 2 and not item["output"]["more"]]
    rounds = [item for item in operations if item["kind"] == "round" and item["status"] == 2]
    state = (rounds[-1]["output"].get("state") or {}) if rounds else {}
    labels = {node["id"]: node["title"] for node in state.get("trace", [])}

    def step_stage(item):
        parts = item["operation_key"].split(":")
        if len(parts) >= 4:
            return labels.get(parts[2], parts[2])
        return stages.get(parts[1], "")

    return dict(**summary(row), workflow_trace=state.get("trace", []), skipped=state.get("skipped", []), input=row["input"], answer=completed[-1]["output"]["answer"] if completed else "",
        steps=[dict(node=item["kind"], stage=step_stage(item), status=item["status"], step_id=str(item["id"]),
            attempt_id=str(item["attempt_id"]), duration_ms=item["duration_ms"], output=None,
            completed_at=iso_date(item["modify_date"])) for item in operations if item["kind"] != "round"],
        events=[dict(sequence=item["sequence"], type=item["event_type"], payload=item["payload"],
            created_at=iso_date(item["emitted_at"])) for item in reversed(events)],
        costs=[dict(attempt_id=str(item["id"]), status=item["status"], currency=item["currency"],
            cost=str(item["cost_amount"]), reserved=str(item["reserved_amount"] if item["status"] == 1 else Decimal(0)),
            tokens=item["prompt_tokens"] + item["completion_tokens"]) for item in attempts])


@router.get("/metrics", summary="当前Agent本人任务指标，不跨员工汇总或使用单据号作标签")
async def metrics(agent_id: PathId, actor: Employee, db: Database, request: Request):
    await access(request, db, actor, agent_id)
    from blm_ai_platform.workers.agent_store import clock
    counts = (await db.execute(sa.select(agent_run.c.status, sa.func.count()).where(owned(actor, agent_id))
        .group_by(agent_run.c.status))).all()
    expired = await db.scalar(sa.select(sa.func.count()).select_from(agent_run).where(owned(actor, agent_id),
        agent_run.c.status == 2, agent_run.c.lease_until <= await clock(db)))
    costs = (await db.execute(sa.select(operation.c.kind, sa.func.count(), sa.func.avg(operation.c.duration_ms))
        .join(agent_run, agent_run.c.id == operation.c.run_id).where(owned(actor, agent_id), common_filter(operation))
        .group_by(operation.c.kind))).all()
    blocked = await db.scalar(sa.select(sa.func.count()).select_from(agent_run).where(owned(actor, agent_id),
        agent_run.c.error_code.in_(["agent_task_limit", "agent_tool_limit", "monthly_budget_exceeded", "budget_not_configured"])))
    return dict(status_counts={STATES[status]: count for status, count in counts}, expired_leases=expired,
        budget_blocks=blocked, operations=[dict(kind=kind, count=count, average_ms=int(duration or 0)) for kind, count, duration in costs])


@router.get("/cost-summary", summary="汇总本人指定版本正式任务的成本")
async def version_cost_summary(agent_id: PathId, version_id: PathId, actor: Employee, db: Database, request: Request):
    await access(request, db, actor, agent_id)
    scope = sa.and_(owned(actor, agent_id), agent_run.c.agent_version_id == version_id)
    tasks, succeeded = (await db.execute(sa.select(sa.func.count(),
        sa.func.count(sa.case((agent_run.c.status == 3, 1)))).where(scope))).one()
    attempts = sa.select(operation.c.attempt_id).join(agent_run, agent_run.c.id == operation.c.run_id).where(
        scope, common_filter(operation), operation.c.attempt_id > 0).distinct()
    settled = usage_attempt.c.status.in_([2, 3])
    pending = usage_attempt.c.status == 1
    rows = (await db.execute(sa.select(usage_attempt.c.currency,
        sa.func.sum(sa.case((settled, usage_attempt.c.cost_amount), else_=0)).label("settled"),
        sa.func.sum(sa.case((pending, usage_attempt.c.reserved_amount), else_=0)).label("pending"),
        sa.func.count(sa.case((pending, 1))).label("pending_attempts"),
    ).where(common_filter(usage_attempt), usage_attempt.c.user_id == int(actor.id),
        usage_attempt.c.id.in_(attempts)).group_by(usage_attempt.c.currency))).mappings().all()
    return dict(version_id=str(version_id), tasks=tasks, succeeded=succeeded, currencies=[
        dict(currency=row["currency"], settled=str(row["settled"]), pending=str(row["pending"]),
            pending_attempts=row["pending_attempts"],
            cost_per_success=str(round(row["settled"] / succeeded, 6)) if succeeded else None)
        for row in rows])


@router.post("/{run_id}/reconcile", summary="费用已核对后关闭未知结果任务，不重发模型或工具")
async def reconcile(agent_id: PathId, run_id: PathId, actor: Employee, db: Database, request: Request):
    await access(request, db, actor, agent_id, execute=True)
    run = (await db.execute(sa.select(agent_run).where(owned(actor, agent_id), agent_run.c.id == run_id)
        .with_for_update())).mappings().one_or_none()
    if not run or run["status"] != 8:
        raise AppError(409, "agent_reconciliation_unavailable", "任务不处于结果核验状态")
    pending = await db.scalar(sa.select(usage_attempt.c.id).join(operation, operation.c.attempt_id == usage_attempt.c.id)
        .where(common_filter(usage_attempt), operation.c.run_id == run_id, operation.c.tenant_id == 0,
            usage_attempt.c.status == 1).limit(1))
    if pending:
        raise AppError(409, "agent_cost_reconciliation_required", "仍有未知用量，请先由有权人员核对费用账本")
    await db.execute(agent_run.update().where(agent_run.c.id == run_id).values(status=4, error_code="agent_result_unavailable"))
    await RunStore(request.app.state.storage.session_factory, run_mode=1)._event(db, run, "run.reconciled", {})
    await db.commit()
    return await snapshot(db, actor, agent_id, run_id)


@router.get("/{run_id}", summary="本人任务进度、业务结果与实际尝试费用，不返回原始提示词")
async def detail(agent_id: PathId, run_id: PathId, actor: Employee, db: Database, request: Request):
    await access(request, db, actor, agent_id)
    return await snapshot(db, actor, agent_id, run_id)


@router.post("/{run_id}/cancel", summary="请求协同取消，保留已发生费用")
async def cancel(agent_id: PathId, run_id: PathId, actor: Employee, db: Database, request: Request):
    await access(request, db, actor, agent_id, execute=True)
    row = (await db.execute(sa.select(agent_run).where(owned(actor, agent_id), agent_run.c.id == run_id)
        .with_for_update())).mappings().one_or_none()
    if not row:
        raise AppError(404, "agent_run_missing", "任务不存在或不可见")
    if row["status"] in {1, 2} and not row["cancel_requested"]:
        await db.execute(agent_run.update().where(agent_run.c.id == run_id).values(cancel_requested=1))
        await RunStore(request.app.state.storage.session_factory, run_mode=1)._event(db, row, "run.cancel_requested", {})
    await db.commit()
    return await snapshot(db, actor, agent_id, run_id)


@router.get("/{run_id}/events", summary="已有任务的完整快照订阅；重新鉴权，断线不重提任务")
async def events(agent_id: PathId, run_id: PathId, actor: Employee, db: Database, request: Request):
    await access(request, db, actor, agent_id)
    await snapshot(db, actor, agent_id, run_id)
    await db.rollback()
    async def stream():
        previous = None
        for _ in range(30):
            if await request.is_disconnected():
                return
            try:
                current = await require_browser_principal(request)
                if current.id != actor.id:
                    raise AppError(403, "agent_principal_changed", "当前主体已变化")
                await enabled(request)
                async with request.app.state.storage.session_factory() as session:
                    await access(request, session, current, agent_id)
                    value = await snapshot(session, current, agent_id, run_id)
            except AppError as error:
                yield "event: access.revoked\ndata: " + json.dumps(dict(code=error.code)) + "\n\n"
                return
            if value != previous:
                yield f"id: {value['event_sequence']}\nevent: run.snapshot\ndata: {json.dumps(value, ensure_ascii=False)}\n\n"
                previous = value
            else:
                yield ": heartbeat\n\n"
            if value["status"] not in {"queued", "running"}:
                return
            await asyncio.sleep(2)
    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})
