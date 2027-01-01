"""按已发布快照核对依赖，不重新生成候选或调用模型。"""

import sqlalchemy as sa

from blm_ai_platform.mcp_gateway.business_api import active_api_tools
from blm_ai_platform.platform_gateway.access import common_filter
from blm_ai_platform.platform_gateway.access_models import model_product, model_route
from blm_ai_platform.platform_gateway.agent_models import agent, agent_version
from blm_ai_platform.platform_gateway.agents import canonical_hash
from blm_ai_platform.platform_gateway.skill_models import skill, skill_version
from blm_ai_platform.shared.authorization import capable, resource_allowed


async def publication_impacts(db, actor, settings, page, search, changed_only):
    a, v = agent.c, agent_version.c
    query = sa.select(a.id, a.name, a.published_version_id, v.version_no, v.artifact, v.artifact_hash).select_from(
        agent.outerjoin(agent_version, sa.and_(v.agent_id == a.id, v.id == a.published_version_id,
                                              common_filter(agent_version)))
    ).where(common_filter(agent), a.status == 1).order_by(a.id.desc())
    published = {str(row.id): row for row in await db.execute(query)
                 if resource_allowed(actor, "agent", row.id, "view")}
    m, r = model_product.c, model_route.c
    models = {str(row.id): row for row in await db.execute(
        sa.select(m.id, m.name, m.published_route_id, r.version).select_from(model_product.join(
            model_route, sa.and_(r.product_id == m.id, r.id == m.published_route_id)
        )).where(common_filter(model_product), common_filter(model_route), m.status == 1))}
    s, sv = skill.c, skill_version.c
    skills = {str(row.id): row for row in await db.execute(
        sa.select(s.id, s.name, s.published_version_id, sv.version).select_from(skill.join(
            skill_version, sa.and_(sv.skill_id == s.id, sv.id == s.published_version_id)
        )).where(common_filter(skill), common_filter(skill_version), s.status == 1))}
    tools = {tool.name: canonical_hash(tool.model_dump(mode="json")) for tool in await active_api_tools(db, settings)}
    items = []
    offset = (page - 1) * 10
    total = 0
    keyword = search.casefold()

    def add(label, fixed, current, reason="", via=""):
        nonlocal total
        if changed_only and not reason:
            return
        if keyword and keyword not in f"{owner.name} {via} {label}".casefold():
            return
        if offset <= total < offset + 10:
            items.append(dict(agent_id=str(owner.id), name=owner.name, version=owner.version_no,
                              via=via, dependency=label, fixed=fixed, current=current, reason=reason))
        total += 1

    def inspect_dependencies(snapshot, via=""):
        config = snapshot.get("coordination", {})
        for route in [snapshot["model"], *config.get("models", {}).values()]:
            key = route["product_id"]
            fixed = "v" + str(route["route_version"]) if "route_version" in route else "路由 " + route["route_id"]
            if not resource_allowed(actor, "model", key, "invoke"):
                add("模型", fixed, "不可见", "本人无调用权", via)
                continue
            model = models.get(key)
            if not model:
                add("模型 " + key, fixed, "不可用", "模型停用或路由缺失", via)
                continue
            current = "v" + str(model.version) if "route_version" in route else "路由 " + str(model.published_route_id)
            changed = str(model.published_route_id) != route["route_id"]
            add("模型 " + model.name, fixed, current, "发布路由变化" if changed else "", via)
        for ref in snapshot.get("skills", []):
            fixed = "v" + str(ref["version"])
            if not capable(actor, "skill:read") or not resource_allowed(actor, "skill", ref["id"], "use"):
                add("技能", fixed, "不可见", "本人无使用权", via)
                continue
            live = skills.get(ref["id"])
            if not live:
                add("技能 " + ref["id"], fixed, "不可用", "技能停用或缺失", via)
                continue
            changed = str(live.published_version_id) != ref["version_id"]
            add("技能 " + live.name, fixed, f"v{live.version}", "技能版本变化" if changed else "", via)
        for ref in snapshot.get("tools", []):
            name = ref["name"]
            if not capable(actor, "tool:" + name + ":call"):
                add("工具", "—", "不可见", "本人无调用权", via)
                continue
            digest = tools.get(name, "")
            reason = "工具不可用" if not digest else "工具契约变化" if digest != ref["contract_hash"] else ""
            add("工具 " + name, ref["contract_hash"][:12], digest[:12] or "不可用", reason, via)

    valid = {key for key, row in published.items() if row.artifact and canonical_hash(row.artifact) == row.artifact_hash}
    for key, owner in published.items():
        if key not in valid:
            add("发布快照", str(owner.published_version_id), "不可用", "版本缺失或摘要异常")
            continue
        if not capable(actor, "agent:run") or not resource_allowed(actor, "agent", owner.id, "run"):
            add("Chat 入口", f"v{owner.version_no}", "不可选", "本人无执行权")
        inspect_dependencies(owner.artifact)
        # 只允许普通成员。成员已切版时不能用新快照推断旧版的间接依赖。
        for node in owner.artifact.get("coordination", {}).get("nodes", []):
            member = published.get(node["agent_id"])
            fixed = "v" + str(node["version"])
            label = "成员 " + node["name"]
            if not member or not member.artifact:
                add(label, fixed, "不可用", "成员停用或缺失")
                continue
            current = f"v{member.version_no}"
            if str(member.published_version_id) != node["version_id"]:
                add(label, fixed, current, "成员版本变化")
            elif member.artifact_hash != node["hash"] or node["agent_id"] not in valid:
                add(label, fixed, current, "成员摘要异常")
            else:
                allowed = capable(actor, "agent:run") and resource_allowed(actor, "agent", member.id, "run")
                add(label, fixed, current, "" if allowed else "本人无成员执行权")
                inspect_dependencies(member.artifact, member.name)
    return dict(items=items, total=total, runtime_enabled=settings.agent_runtime_enabled)
