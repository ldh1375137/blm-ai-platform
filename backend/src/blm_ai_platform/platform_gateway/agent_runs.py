"""候选版本的固定沙箱任务入口，不开放正式执行或模型、业务工具调用"""

import asyncio
import json
from typing import Annotated

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import Field, model_validator

from blm_ai_platform.platform_gateway.access import Database, Employee, Page, PathId, common_filter, iso_date, modification
from blm_ai_platform.platform_gateway.admin import require_browser_principal
from blm_ai_platform.platform_gateway.agent_runtime_models import agent_event, agent_run
from blm_ai_platform.platform_gateway.agent_schemas import AgentSchema, ObjectId
from blm_ai_platform.platform_gateway.agents import definition, enabled
from blm_ai_platform.shared.db.schema import BUSINESS_TOOL_CONFIG_REVISIONS
from blm_ai_platform.shared.authorization import require_capability, require_resource
from blm_ai_platform.shared.browser_auth import protect_browser_request
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.workers.agent_store import RunStore
from blm_ai_platform.workers.checkpoint_models import step


async def sandbox_enabled(request: Request):
    if not request.app.state.settings.agent_sandbox_enabled:
        raise AppError(404, "agent_sandbox_disabled", "Agent沙箱任务尚未启用")


router = APIRouter(prefix="/api/v1/agents/{agent_id}/sandbox-runs", tags=["agent-sandbox"],
    dependencies=[Depends(protect_browser_request), Depends(enabled), Depends(sandbox_enabled)])
STATES = {1: "queued", 2: "running", 3: "succeeded", 4: "failed", 5: "cancelled",
    6: "waiting_approval", 7: "waiting_external", 8: "reconciling"}


class SandboxInput(AgentSchema):
    version_id: ObjectId
    request_key: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    request: str = Field(min_length=1, max_length=8000)

    @model_validator(mode="after")
    def valid_input(self):
        if int(self.version_id) >= 2**63 or not self.request.strip():
            raise ValueError("版本标识或输入无效")
        return self


async def access(db, actor, agent_id, *, run=False):
    require_capability(actor, "agent:read")
    require_resource(actor, "agent", agent_id, "view")
    if run:
        require_capability(actor, "agent:run")
        require_resource(actor, "agent", agent_id, "run")
    if await db.scalar(sa.text("SELECT version_num FROM alembic_version")) not in {"20261228_0031", "20261228_0032", "20261229_0033", "20261230_0034", *BUSINESS_TOOL_CONFIG_REVISIONS}:
        raise AppError(503, "agent_checkpoint_migration_required", "Agent沙箱任务需完成0031迁移及独立授权")
    await definition(db, agent_id)


def owned(actor, agent_id):
    return sa.and_(common_filter(agent_run), agent_run.c.agent_id == agent_id,
        agent_run.c.initiator_user_id == int(actor.id), agent_run.c.run_mode == 2)


def summary(row):
    return dict(id=str(row["id"]), agent_id=str(row["agent_id"]), version_id=str(row["agent_version_id"]),
        status=STATES[row["status"]], cancel_requested=bool(row["cancel_requested"]),
        error_code=row["error_code"], event_sequence=row["event_sequence"],
        created_at=iso_date(row["create_date"]), deadline_at=iso_date(row["deadline_at"]))


async def snapshot(db, actor, agent_id, run_id):
    row = (await db.execute(sa.select(agent_run).where(owned(actor, agent_id),
        agent_run.c.id == run_id))).mappings().one_or_none()
    if row is None:
        raise AppError(404, "agent_run_missing", "沙箱任务不存在或不可见")
    # 同一次快照以已读事件序号为界，避免轮询期间读到部分新步骤或事件
    events = (await db.execute(sa.select(agent_event).where(common_filter(agent_event),
        agent_event.c.run_id == run_id, agent_event.c.sequence <= row["event_sequence"])
        .order_by(agent_event.c.sequence.desc()).limit(100))).mappings().all()
    steps = (await db.execute(sa.select(step).where(common_filter(step), step.c.run_id == run_id)
        .order_by(step.c.checkpoint_seq, step.c.id).limit(100))).mappings().all()
    return dict(**summary(row), input=row["input"], steps=[dict(node=item["node_key"],
        output=item["output"], completed_at=iso_date(item["create_date"])) for item in steps],
        events=[dict(sequence=item["sequence"], type=item["event_type"], payload=item["payload"],
            created_at=iso_date(item["emitted_at"])) for item in reversed(events)])


@router.post("", status_code=201, summary="以当前主体提交固定沙箱；幂等重放不创建新任务")
async def submit(agent_id: PathId, body: SandboxInput, actor: Employee, db: Database, request: Request):
    await access(db, actor, agent_id, run=True)
    await db.rollback()
    return await RunStore(request.app.state.storage.session_factory).submit_sandbox(agent_id=agent_id,
        version_id=int(body.version_id), initiator_user_id=int(actor.id), department_id=int(actor.department_id),
        request_key=body.request_key, request=body.request)


@router.get("", summary="只列本人且有Agent查看权限的沙箱任务")
async def listing(agent_id: PathId, actor: Employee, db: Database, page: Page = 1,
    status: Annotated[int | None, Query(ge=1, le=8)] = None):
    await access(db, actor, agent_id)
    conditions = [owned(actor, agent_id)]
    if status is not None:
        conditions.append(agent_run.c.status == status)
    total = await db.scalar(sa.select(sa.func.count()).select_from(agent_run).where(*conditions))
    rows = (await db.execute(sa.select(agent_run).where(*conditions)
        .order_by(agent_run.c.create_date.desc(), agent_run.c.id.desc()).offset((page - 1) * 20).limit(20))).mappings().all()
    return dict(items=[summary(row) for row in rows], total=total, page=page, page_size=20)


@router.get("/{run_id}", summary="读取本人沙箱任务、已完成步骤与最近100条事件")
async def detail(agent_id: PathId, run_id: PathId, actor: Employee, db: Database):
    await access(db, actor, agent_id)
    return await snapshot(db, actor, agent_id, run_id)


@router.post("/{run_id}/cancel", summary="请求取消本人沙箱；终态重放不重复追加事件")
async def cancel(agent_id: PathId, run_id: PathId, actor: Employee, db: Database, request: Request,
    body: AgentSchema | None = None):
    await access(db, actor, agent_id, run=True)
    row = (await db.execute(sa.select(agent_run).where(owned(actor, agent_id), agent_run.c.id == run_id)
        .with_for_update())).mappings().one_or_none()
    if row is None:
        raise AppError(404, "agent_run_missing", "沙箱任务不存在或不可见")
    if row["status"] in {1, 2, 6, 7} and not row["cancel_requested"]:
        await db.execute(agent_run.update().where(agent_run.c.id == run_id).values(
            cancel_requested=1, **modification(actor)))
        await RunStore(request.app.state.storage.session_factory)._event(db, row, "run.cancel_requested", {})
    await db.commit()
    return await snapshot(db, actor, agent_id, run_id)


@router.get("/{run_id}/events", summary="订阅已有沙箱任务；每轮重新核对主体及对象权限")
async def events(agent_id: PathId, run_id: PathId, actor: Employee, db: Database, request: Request):
    await access(db, actor, agent_id)
    await snapshot(db, actor, agent_id, run_id)
    await db.rollback()

    async def stream():
        previous = None
        # 有界连接结束后只允许重新GET，不重提任务；流内鉴权失败立即停止发送任务内容
        for _ in range(30):
            if await request.is_disconnected():
                return
            try:
                await enabled(request)
                await sandbox_enabled(request)
                principal = await require_browser_principal(request)
                if principal.id != actor.id:
                    raise AppError(403, "agent_principal_changed", "登录主体已变化")
                async with request.app.state.storage.session_factory() as session:
                    await access(session, principal, agent_id)
                    value = await snapshot(session, principal, agent_id, run_id)
            except AppError as error:
                yield "event: access.revoked\ndata: " + json.dumps(dict(code=error.code)) + "\n\n"
                return
            if value != previous:
                yield f"id: {value['event_sequence']}\nevent: run.snapshot\ndata: {json.dumps(value, ensure_ascii=False)}\n\n"
                previous = value
            else:
                yield ": heartbeat\n\n"
            if value["status"] not in {"queued", "running", "waiting_approval", "waiting_external"}:
                return
            await asyncio.sleep(2)

    return StreamingResponse(stream(), media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
