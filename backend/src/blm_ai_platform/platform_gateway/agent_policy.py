"""Agent固定产物与调用前任务限额"""

from decimal import Decimal

import sqlalchemy as sa

from blm_ai_platform.platform_gateway.agent_models import agent_version
from blm_ai_platform.platform_gateway.agent_runtime_models import agent_run
from blm_ai_platform.platform_gateway.agents import canonical_hash
from blm_ai_platform.platform_gateway.invocation_models import usage_attempt
from blm_ai_platform.shared.authorization import require_capability, require_resource
from blm_ai_platform.shared.errors import AppError


def verify_readonly_snapshot(version):
    artifact = version["artifact"]
    if canonical_hash(artifact) != version["artifact_hash"]:
        raise AppError(409, "agent_artifact_invalid", "固定版本摘要不一致")
    graph = artifact.get("graph", {})
    if graph.get("template") != "readonly-tools-v1" or graph.get("writes_enabled") is not False:
        raise AppError(409, "agent_template_invalid", "正式执行仅支持受控只读模板")
    return artifact


def workflow_models(artifact):
    config = artifact.get("coordination", {})
    routes = [artifact["model"], *config.get("models", {}).values()]
    routes.extend(n["model"] for n in config.get("nodes", []) if "model" in n)
    result = {}
    for route in routes:
        if result.setdefault(route["product_id"], route["route_id"]) != route["route_id"]:
            raise AppError(409, "agent_model_changed", "同一模型引用了不同路由，请重新发布相关成员")
    return result


async def current_artifact(db, run, actor):
    require_capability(actor, "agent:run")
    require_resource(actor, "agent", run["agent_id"], "run")
    require_resource(actor, "agent", run["agent_id"], "view")
    if str(run["initiator_user_id"]) != actor.id:
        raise AppError(403, "agent_identity_changed", "任务执行主体不一致")
    version = (await db.execute(sa.select(agent_version).where(agent_version.c.id == run["agent_version_id"],
        agent_version.c.agent_id == run["agent_id"], agent_version.c.tenant_id == 0,
        agent_version.c.is_deleted == 0))).mappings().one_or_none()
    if not version or version["artifact_hash"] != run["artifact_hash"]:
        raise AppError(409, "agent_artifact_invalid", "任务固定版本摘要不一致")
    artifact = verify_readonly_snapshot(version)
    nodes = artifact.get("coordination", {}).get("nodes")
    if nodes:
        from blm_ai_platform.platform_gateway.agent_coordination import resolve_members
        artifact = dict(artifact, members=await resolve_members(db, actor, nodes))
    for product_id in workflow_models(artifact):
        require_resource(actor, "model", product_id, "invoke")
    for item in artifact.get("skills", []):
        require_resource(actor, "skill", item["id"], "use")
    return artifact


def enforce_task_budget(limits, attempts, *, amount, currency, tokens):
    if currency != limits["currency"]:
        raise AppError(409, "agent_currency_changed", "任务与当前预算币种不一致")
    consumed = sum((row["reserved_amount"] if row["status"] == 1 else row["cost_amount"] for row in attempts), Decimal(0))
    token_total = sum(int((row["price_snapshot"] or {}).get("token_bound", 0)) if row["status"] == 1
        else row["prompt_tokens"] + row["completion_tokens"] for row in attempts)
    if (len(attempts) >= limits["max_model_calls"] or consumed + amount > Decimal(limits["max_cost"])
        or token_total + tokens > limits["max_tokens"]):
        raise AppError(429, "agent_task_limit", "任务模型次数、金额或Token上限不足")


async def reserve_task_budget(db, actor, context, route, amount, currency, tokens):
    from blm_ai_platform.platform_gateway.agent_delivery_models import operation
    from blm_ai_platform.workers.agent_store import clock
    require_capability(actor, "model:invoke")
    row = (await db.execute(sa.select(agent_run).where(agent_run.c.id == context["run_id"],
        agent_run.c.tenant_id == 0, agent_run.c.is_deleted == 0).with_for_update())).mappings().one_or_none()
    now = await clock(db)
    if (not row or row["run_mode"] not in {1, 3} or row["status"] != 2 or row["cancel_requested"]
        or row["fence_token"] != context["fence_token"] or row["lease_owner"] != context["lease_owner"]
        or row["lease_until"] <= now or row["deadline_at"] <= now):
        raise AppError(409, "agent_lease_lost", "调用前任务租约已失效")
    artifact = await current_artifact(db, row, actor)
    expected = context.get("product_id", artifact["model"]["product_id"])
    if str(route["id"]) != workflow_models(artifact).get(expected):
        raise AppError(409, "agent_model_changed", "模型路由已变化，请重新生成候选并评测发布")
    records = (await db.execute(sa.select(usage_attempt).join(operation,
        operation.c.attempt_id == usage_attempt.c.id).where(operation.c.run_id == row["id"],
        operation.c.tenant_id == 0, usage_attempt.c.tenant_id == 0))).mappings().all()
    enforce_task_budget(artifact["limits"], records, amount=amount, currency=currency, tokens=tokens)


def validate_tool(artifact, tools, name, actor):
    require_capability(actor, "tool:" + name + ":call")
    frozen = next((item for item in artifact["tools"] if item["name"] == name), None)
    current = next((tool for tool in tools if tool.name == name), None)
    if not frozen or not current or canonical_hash(current.model_dump(mode="json")) != frozen["contract_hash"]:
        raise AppError(409, "agent_tool_changed", "工具不在固定白名单中或契约已变化")
    return current
