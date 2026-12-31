"""只读协同与工作流。版本记录引用，检查点记录调度进度，模型不能指定执行身份。"""

import json
from decimal import Decimal

import sqlalchemy as sa

from blm_ai_platform.platform_gateway.access import common_filter
from blm_ai_platform.platform_gateway.agent_models import agent, agent_version
from blm_ai_platform.platform_gateway.agent_policy import verify_readonly_snapshot
from blm_ai_platform.shared.authorization import capable, require_resource, resource_allowed
from blm_ai_platform.shared.errors import AppError


def published_members():
    return sa.select(agent_version).join(agent, agent.c.published_version_id == agent_version.c.id).where(
        common_filter(agent), common_filter(agent_version), agent.c.status == 1, agent.c.id == agent_version.c.agent_id)


async def member_options(db, actor):
    if not capable(actor, "agent:run"):
        return []
    choices = []
    query = published_members().order_by(agent.c.id)
    if not actor.admin:
        allowed = [int(item["resource_id"]) for item in actor.resource_access
            if item["resource_type"] == "agent" and item["environment"] == actor.environment and item["action"] == "run"]
        query = query.where(agent.c.id.in_(allowed))
    for row in (await db.execute(query)).mappings():
        config = row["artifact"].get("coordination", {})
        if not config.get("delegatable") or not all(resource_allowed(actor, "agent", row["agent_id"], action)
                for action in ("view", "run")):
            continue
        choices.append(dict(id=str(row["agent_id"]), name=row["artifact"]["name"], specialty=config["specialty"],
            version=row["version_no"], model_id=row["artifact"]["model"]["product_id"]))
    return choices


async def resolve_members(db, actor, nodes):
    if not nodes:
        return {}
    if not capable(actor, "agent:run"):
        raise AppError(403, "permission_denied", "协同需要 Agent 运行权限")
    ids = [int(node["agent_id"]) for node in nodes]
    for ident in ids:
        for action in ("view", "run"):
            require_resource(actor, "agent", ident, action)
    rows = (await db.execute(published_members().where(agent.c.id.in_(ids)))).mappings()
    members = {str(row["agent_id"]): row for row in rows}
    for node in nodes:
        row = members.get(node["agent_id"])
        if not row or ("version_id" in node and (str(row["id"]) != node["version_id"]
                or row["artifact_hash"] != node["hash"])):
            raise AppError(409, "agent_member_changed", "子 Agent 已停用或版本发生变化，请重新生成候选并评测")
        child = verify_readonly_snapshot(row)
        config = child.get("coordination", {})
        if config.get("mode") != "single" or not config.get("delegatable"):
            raise AppError(409, "agent_member_invalid", "只能引用开放协同的普通 Agent")
        require_resource(actor, "model", child["model"]["product_id"], "invoke")
        for skill in child["skills"]:
            require_resource(actor, "skill", skill["id"], "use")
    return members


async def freeze(db, actor, parent_id, config, model, tools, limits):
    if config.mode == "single" and not config.specialty and not config.delegatable:
        return {}
    spec = config.model_dump()
    if config.mode == "graph":
        refs = list(dict.fromkeys(n.target for n in config.workflow.nodes if n.kind == "agent"))
        if len(refs) > 5:
            raise AppError(422, "workflow_members", "最多引用五个不同的普通 Agent")
        spec["nodes"] = [dict(agent_id=key) for key in refs]
    else:
        spec.pop("workflow", None)
    nodes = spec["nodes"]
    if any(int(node["agent_id"]) == int(parent_id) for node in nodes):
        raise AppError(422, "agent_recursive", "禁止 Agent 引用自身")
    members = await resolve_members(db, actor, nodes)
    required = 1 + int(config.review) + int(config.mode == "team")
    allowed = {tool["name"]: tool["contract_hash"] for tool in tools}
    for node in nodes:
        row = members[node["agent_id"]]
        child = row["artifact"]
        node["model"] = {key: child["model"][key] for key in ("product_id", "route_id")}
        if any(allowed.get(tool["name"]) != tool["contract_hash"] for tool in child["tools"]):
            raise AppError(422, "agent_member_tools", "主任务需明确授权子 Agent 所用的全部只读工具")
        cap = child["limits"]
        if (limits["currency"] != cap["currency"] or Decimal(limits["max_cost"]) > Decimal(cap["max_cost"])
                or any(limits[key] > cap[key] for key in ("max_tokens", "max_tool_calls", "node_timeout_seconds", "run_timeout_seconds"))):
            raise AppError(422, "agent_member_limits", "主任务预算、工具次数及超时不能超过子 Agent 的限制")
        node.update(version_id=str(row["id"]), version=row["version_no"], hash=row["artifact_hash"],
            name=child["name"], specialty=child["coordination"]["specialty"])
        required += 1 + int(bool(child["tools"]) and cap["max_model_calls"] > 1 and limits["max_tool_calls"] > 0)
    if config.mode == "graph":
        from blm_ai_platform.platform_gateway.agent_workflow import freeze_graph
        spec.update(await freeze_graph(db, actor, config.workflow, members, allowed, limits))
        return {"coordination": spec}
    if required > limits["max_model_calls"]:
        raise AppError(422, "agent_steps_limit", f"请减少节点或将模型调用上限提高到至少 {required} 次")
    return {"coordination": spec}


def planned_steps(content, nodes):
    try:
        plan = json.loads(content)
    except (ValueError, RecursionError):
        plan = None
    allowed = {n["agent_id"] for n in nodes}
    if not isinstance(plan, list) or not 1 <= len(plan) <= len(nodes):
        raise AppError(422, "agent_plan_invalid", "任务计划须为非空的授权节点列表")
    result = []
    for step in plan:
        if (not isinstance(step, dict) or set(step) != {"agent_id", "goal"}
                or not isinstance(step["agent_id"], str) or step["agent_id"] not in allowed
                or not isinstance(step["goal"], str) or not 1 <= len(step["goal"].strip()) <= 500):
            raise AppError(422, "agent_plan_invalid", "任务计划包含未授权、重复或无效的分工")
        allowed.remove(step["agent_id"])
        result.append(step)
    return result


def initial_state(config):
    return dict(stage="plan" if config["mode"] == "team" else "member",
        pending=[{k: n[k] for k in ("agent_id", "goal", "when_contains")} for n in config["nodes"]],
        evidence=[], skipped=[], turns=0)


def advance(state, config, content):
    stage = state["stage"]
    if stage == "plan":
        state["pending"] = planned_steps(content, config["nodes"])
    elif stage == "member":
        step = state["pending"].pop(0)
        state["evidence"].append(dict(agent_id=step["agent_id"], goal=step["goal"], answer=content[:6000]))
        while state["pending"] and state["pending"][0].get("when_contains", "") not in content:
            skipped = state["pending"].pop(0)
            state["skipped"].append(next(n["name"] for n in config["nodes"] if n["agent_id"] == skipped["agent_id"]))
    elif stage == "review":
        state["review"] = content[:4000]
    else:
        return False
    state["turns"] = 0
    state["stage"] = "member" if state["pending"] else "review" if config["review"] and stage != "review" else "summary"
    return True


def stage_input(parent, members, state, question, remaining):
    stage = state["stage"]
    config = parent["coordination"]
    material = dict(question=question, evidence=state["evidence"], skipped=state["skipped"])
    current = parent
    tools = []
    label = {"plan": "任务规划", "review": "证据复核", "summary": "汇总回答"}.get(stage)
    if stage == "member":
        step = state["pending"][0]
        current = members[step["agent_id"]]["artifact"]
        label = current["name"]
        material["goal"] = step["goal"]
        instruction = "只完成分配的子任务，给出可核实证据及缺失信息。"
        # 给后续节点、复核和汇总留足轮次，避免第一个节点消耗整个任务预算。
        tail = state["pending"][1:]
        reserve = 1 + int(config["review"]) + sum(1 + int(bool(members[n["agent_id"]]["artifact"]["tools"])) for n in tail)
        if remaining > reserve + 1 and state["turns"] + 1 < current["limits"]["max_model_calls"]:
            tools = current["tools"]
    elif stage == "plan":
        material["choices"] = [{k: n[k] for k in ("agent_id", "name", "specialty", "goal")} for n in config["nodes"]]
        instruction = '按问题选择必要的角色，按执行顺序分配任务。只输出 JSON 数组 [{"agent_id":"数字ID","goal":"具体子任务"}]，每人最多一次，至少一人。'
    elif stage == "review":
        instruction = "复核已有证据，指出矛盾、遗漏和无法确认的结论，不执行工具。"
    else:
        material["review"] = state.get("review", "")
        instruction = "根据已执行步骤的证据和复核意见汇总回答，注明未验证内容，不把跳过的步骤当成已执行。"
    return current, tools, label, instruction, json.dumps(material, ensure_ascii=False)
