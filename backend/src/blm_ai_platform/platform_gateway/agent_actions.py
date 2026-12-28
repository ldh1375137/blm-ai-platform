"""沙箱审批与回执核验；不提供真实业务写工具"""

from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import Field
import sqlalchemy as sa

from blm_ai_platform.platform_gateway.access import Database, Employee, PathId, common_filter
from blm_ai_platform.platform_gateway.agent_delivery_models import action, receipt
from blm_ai_platform.platform_gateway.agent_models import agent_version
from blm_ai_platform.platform_gateway.agent_runtime_models import agent_run
from blm_ai_platform.platform_gateway.agent_runs import access, sandbox_enabled
from blm_ai_platform.platform_gateway.agent_schemas import AgentSchema
from blm_ai_platform.platform_gateway.agents import canonical_hash, enabled
from blm_ai_platform.shared.authorization import require_capability, require_resource
from blm_ai_platform.shared.browser_auth import protect_browser_request
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.workers.agent_store import RunStore, clock, identifier

router = APIRouter(prefix="/api/v1/agents/{agent_id}/actions", tags=["agent-actions"],
    dependencies=[Depends(protect_browser_request), Depends(enabled), Depends(sandbox_enabled)])


class Proposal(AgentSchema):
    run_id: str = Field(pattern=r"^[1-9][0-9]{0,18}$")
    label: str = Field(min_length=1, max_length=100)
    outcome: Literal["success", "receipt_lost"] = "success"


class Decision(AgentSchema):
    proposal_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    decision: Literal["approve", "reject"]
    request_key: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    reason: str = Field(min_length=1, max_length=300)


def require_approval(actor, run):
    require_capability(actor, "agent:approve")
    require_resource(actor, "agent", run["agent_id"], "approve")
    if int(actor.id) == run["initiator_user_id"]:
        raise AppError(403, "agent_self_approval", "发起人不能审批自己的动作")


def fixed_proposal(run, parameters):
    return canonical_hash(dict(run_id=str(run["id"]), version_id=str(run["agent_version_id"]),
        artifact_hash=run["artifact_hash"], initiator=str(run["initiator_user_id"]), parameters=parameters))


def view(row):
    return dict(id=str(row["id"]), run_id=str(row["run_id"]), proposal_hash=row["proposal_hash"],
        parameters=row["parameters"], status=row["status"], approver_user_id=str(row["approver_user_id"]),
        expires_at=row["expires_at"].isoformat() + "Z", reason=row["reason"])


@router.post("", status_code=201, summary="为本人已完成的固定沙箱结果创建独立审批演练")
async def propose(agent_id: PathId, body: Proposal, actor: Employee, db: Database, request: Request):
    await access(db, actor, agent_id, run=True)
    run = (await db.execute(sa.select(agent_run).where(common_filter(agent_run),
        agent_run.c.id == int(body.run_id), agent_run.c.agent_id == agent_id,
        agent_run.c.run_mode == 2, agent_run.c.initiator_user_id == int(actor.id)).with_for_update())).mappings().one_or_none()
    if not run:
        raise AppError(404, "agent_run_missing", "沙箱任务不存在")
    existing = (await db.execute(sa.select(action).where(common_filter(action), action.c.run_id == run["id"]))).mappings().one_or_none()
    parameters = dict(tool="sandbox.record", label=body.label, outcome=body.outcome)
    digest = fixed_proposal(run, parameters)
    if existing:
        if existing["proposal_hash"] != digest:
            raise AppError(409, "agent_proposal_conflict", "既有提案参数不可替换")
        return view(existing)
    if run["status"] != 3:
        raise AppError(409, "agent_sandbox_not_completed", "先完成沙箱事实步骤，再提交演练提案")
    artifact = await db.scalar(sa.select(agent_version.c.artifact).where(agent_version.c.id == run["agent_version_id"]))
    now = await clock(db)
    expiry = now + timedelta(seconds=artifact["limits"]["approval_ttl_seconds"])
    ident = identifier()
    await db.execute(action.insert().values(id=ident, run_id=run["id"], proposal_hash=digest, parameters=parameters,
        status=1, expires_at=expiry, create_user_id=int(actor.id)))
    await db.execute(agent_run.update().where(agent_run.c.id == run["id"]).values(status=6,
        deadline_at=expiry, fence_token=agent_run.c.fence_token + 1))
    await RunStore(request.app.state.storage.session_factory)._event(db, run, "action.proposed",
        dict(action_id=str(ident), proposal_hash=digest))
    await db.commit()
    return view((await db.execute(sa.select(action).where(action.c.id == ident))).mappings().one())


@router.get("", summary="本人提案或有显式审批资格的待办，按Agent范围过滤")
async def listing(agent_id: PathId, actor: Employee, db: Database):
    require_capability(actor, "agent:read")
    require_resource(actor, "agent", agent_id, "view")
    from blm_ai_platform.shared.authorization import capable, resource_allowed
    reviewer = capable(actor, "agent:approve") and resource_allowed(actor, "agent", agent_id, "approve")
    query = sa.select(action).join(agent_run, action.c.run_id == agent_run.c.id).where(
        common_filter(action), common_filter(agent_run), agent_run.c.agent_id == agent_id, agent_run.c.run_mode == 2)
    if not reviewer:
        query = query.where(agent_run.c.initiator_user_id == int(actor.id))
    rows = (await db.execute(query.order_by(action.c.create_date.desc(), action.c.id.desc()).limit(100))).mappings().all()
    return dict(items=[view(row) for row in rows])


@router.post("/{action_id}/decision", summary="独立审批者绑定提案摘要决定；重复请求不重复执行")
async def decide(agent_id: PathId, action_id: PathId, body: Decision, actor: Employee, db: Database, request: Request):
    # 全部动作路径先锁任务再锁提案，保持与执行、过期收尾一致的锁顺序
    run_id = await db.scalar(sa.select(action.c.run_id).where(common_filter(action), action.c.id == action_id))
    run = (await db.execute(sa.select(agent_run).where(common_filter(agent_run), agent_run.c.id == run_id,
        agent_run.c.agent_id == agent_id, agent_run.c.run_mode == 2).with_for_update())).mappings().one_or_none()
    if not run:
        raise AppError(404, "agent_action_missing", "沙箱提案不存在")
    require_resource(actor, "agent", agent_id, "view")
    require_approval(actor, run)
    item = (await db.execute(sa.select(action).where(action.c.id == action_id).with_for_update())).mappings().one()
    if body.proposal_hash != item["proposal_hash"] or fixed_proposal(run, item["parameters"]) != item["proposal_hash"]:
        raise AppError(409, "agent_proposal_changed", "提案参数或固定版本不一致")
    if item["status"] != 1:
        if (item["decision_key"] == body.request_key and item["approver_user_id"] == int(actor.id)
            and item["reason"] == body.reason and (item["status"] in {2, 5, 6}) == (body.decision == "approve")):
            return view(item)
        raise AppError(409, "agent_action_decided", "提案已有决定或已失效")
    if item["expires_at"] <= await clock(db) or run["cancel_requested"] or run["status"] != 6:
        raise AppError(409, "agent_approval_expired", "提案已过期或任务状态已变化")
    status = 2 if body.decision == "approve" else 3
    await db.execute(action.update().where(action.c.id == action_id).values(status=status,
        approver_user_id=int(actor.id), decision_key=body.request_key, reason=body.reason))
    await db.execute(agent_run.update().where(agent_run.c.id == run["id"]).values(
        status=7 if status == 2 else 4, error_code="" if status == 2 else "agent_action_rejected"))
    await RunStore(request.app.state.storage.session_factory)._event(db, run,
        "action.approved" if status == 2 else "action.rejected", dict(action_id=str(action_id), actor_id=actor.id))
    await db.commit()
    return view((await db.execute(sa.select(action).where(action.c.id == action_id))).mappings().one())


async def process_actions(request, *, limit=50):
    """定时处理沙箱动作；业务回执单独提交，恢复先读回执不重发写入"""
    factory = request.app.state.storage.session_factory
    async with factory() as db:
        ids = (await db.execute(sa.select(action.c.id, action.c.run_id).where(common_filter(action),
            action.c.status.in_([1, 2, 6])).order_by(action.c.id).limit(limit))).all()
    for ident, run_id in ids:
        async with factory.begin() as db:
            run = (await db.execute(sa.select(agent_run).where(agent_run.c.id == run_id,
                agent_run.c.run_mode == 2).with_for_update())).mappings().one_or_none()
            item = (await db.execute(sa.select(action).where(action.c.id == ident).with_for_update())).mappings().one()
            if not run or item["status"] not in {1, 2, 6}:
                continue
            saved = (await db.execute(sa.select(receipt).where(common_filter(receipt), receipt.c.action_id == ident))).mappings().one_or_none()
            now = await clock(db)
            store = RunStore(factory)
            if saved:
                if saved["proposal_hash"] != item["proposal_hash"]:
                    raise AppError(409, "agent_receipt_mismatch", "沙箱回执摘要不一致")
                await db.execute(action.update().where(action.c.id == ident).values(status=5))
                await db.execute(agent_run.update().where(agent_run.c.id == run_id).values(status=3, error_code=""))
                await store._event(db, run, "action.verified", dict(action_id=str(ident), receipt_id=str(saved["id"])))
                continue
            if run["cancel_requested"] or item["expires_at"] <= now:
                await db.execute(action.update().where(action.c.id == ident).values(status=4))
                await db.execute(agent_run.update().where(agent_run.c.id == run_id).values(
                    status=5 if run["cancel_requested"] else 4,
                    error_code="agent_run_cancelled" if run["cancel_requested"] else "agent_approval_expired"))
                await store._event(db, run, "action.expired", dict(action_id=str(ident)))
                continue
            if item["status"] != 2:
                continue
            initiator = await request.app.state.internal_client.get_key_principal(run["initiator_user_id"])
            reviewer = await request.app.state.internal_client.get_key_principal(item["approver_user_id"])
            try:
                require_capability(initiator, "agent:run")
                require_resource(initiator, "agent", run["agent_id"], "run")
                require_approval(reviewer, run)
                if fixed_proposal(run, item["parameters"]) != item["proposal_hash"]:
                    raise AppError(409, "agent_proposal_changed", "提案参数已变化")
            except AppError as error:
                await db.execute(action.update().where(action.c.id == ident).values(status=4))
                await db.execute(agent_run.update().where(agent_run.c.id == run_id).values(status=4, error_code=error.code))
                await store._event(db, run, "action.invalidated", dict(action_id=str(ident), code=error.code))
                continue
            # 独立事务模拟业务系统已执行；平台回执丢失后只能核验，不允许重写
            async with factory.begin() as business:
                await business.execute(receipt.insert().values(id=identifier(), action_id=ident,
                    proposal_hash=item["proposal_hash"], result=dict(sandbox=True, label=item["parameters"]["label"])))
            unknown = item["parameters"]["outcome"] == "receipt_lost"
            await db.execute(action.update().where(action.c.id == ident).values(status=6 if unknown else 5))
            await db.execute(agent_run.update().where(agent_run.c.id == run_id).values(status=8 if unknown else 3))
            await store._event(db, run, "action.reconciling" if unknown else "action.verified", dict(action_id=str(ident)))
