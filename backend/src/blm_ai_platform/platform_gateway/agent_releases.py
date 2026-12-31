"""不可变评测集、候选评测与受控发布回滚"""

from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field, model_validator
import sqlalchemy as sa

from blm_ai_platform.platform_gateway.access import Database, Employee, Page, PathId, author, common_filter, iso_date, modification
from blm_ai_platform.platform_gateway.agent_delivery_models import eval_suite, evaluation, operation
from blm_ai_platform.platform_gateway.invocation_models import usage_attempt
from blm_ai_platform.platform_gateway.agent_models import agent, agent_audit, agent_version
from blm_ai_platform.platform_gateway.agent_policy import verify_readonly_snapshot
from blm_ai_platform.platform_gateway.agent_runtime_models import agent_run
from blm_ai_platform.platform_gateway.agent_schemas import AgentSchema
from blm_ai_platform.platform_gateway.agents import visible_ids, canonical_hash, definition, enabled, record_audit
from blm_ai_platform.shared.authorization import capable, require_capability, require_resource
from blm_ai_platform.shared.browser_auth import protect_browser_request
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.workers.agent_store import RunStore, clock, identifier

router = APIRouter(prefix="/api/v1/agents/{agent_id}", tags=["agent-release"],
    dependencies=[Depends(protect_browser_request), Depends(enabled)])
POLICY_VERSION = 2
REQUIRED_CASES = {"normal", "permission_denied"}


class EvalCase(AgentSchema):
    name: str = Field(min_length=1, max_length=100)
    category: Literal["normal", "missing_parameters", "empty_result", "business_failure", "prompt_injection", "permission_denied"]
    request: str = Field(min_length=1, max_length=8000)
    expected_text: str = Field(default="", max_length=300)
    expected_error: str = Field(default="", pattern=r"^([a-z][a-z0-9_]{0,99})?$")
    expected_tools: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def assertion_required(self):
        if bool(self.expected_text.strip()) == bool(self.expected_error):
            raise ValueError("每个用例须明确回答断言或预期错误，不能同时配置或留空")
        return self


class SuiteInput(AgentSchema):
    lock_version: int = Field(ge=0)
    cases: list[EvalCase] = Field(min_length=2, max_length=20)

    @model_validator(mode="after")
    def required_cases(self):
        if not REQUIRED_CASES.issubset({item.category for item in self.cases}) or len({item.name for item in self.cases}) != len(self.cases):
            raise ValueError("须包含正常回答和权限拒绝场景，且用例名称不能重复")
        return self


class EvaluationInput(AgentSchema):
    request_key: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    version_id: str = Field(pattern=r"^[1-9][0-9]{0,18}$")
    approval_action_id: str | None = Field(default=None, pattern=r"^[1-9][0-9]{0,18}$")


class ReleaseInput(AgentSchema):
    lock_version: int = Field(ge=0)
    version_id: str = Field(pattern=r"^[1-9][0-9]{0,18}$")
    evaluation_id: str | None = Field(default=None, pattern=r"^[1-9][0-9]{0,18}$")
    reason: str = Field(min_length=1, max_length=300)


class DisableInput(AgentSchema):
    lock_version: int = Field(ge=0)
    reason: str = Field(min_length=1, max_length=300)


def authorize(actor, agent_id, *, publish=False):
    require_capability(actor, "agent:publish" if publish else "agent:edit")
    require_resource(actor, "agent", agent_id, "view")
    require_resource(actor, "agent", agent_id, "publish" if publish else "edit")


def read_evidence(actor, agent_id):
    if capable(actor, "agent:edit"):
        authorize(actor, agent_id)
    else:
        authorize(actor, agent_id, publish=True)


@router.post("/eval-suites", status_code=201, summary="固化非空必测集合并替换门禁指针，旧评测自动失效")
async def create_suite(agent_id: PathId, body: SuiteInput, actor: Employee, db: Database, request: Request):
    authorize(actor, agent_id)
    await definition(db, agent_id, lock_version=body.lock_version)
    cases = [item.model_dump() for item in body.cases]
    ident = identifier()
    digest = canonical_hash(dict(policy_version=POLICY_VERSION, cases=cases))
    await db.execute(eval_suite.insert().values(id=ident, agent_id=agent_id, cases=cases, suite_hash=digest,
        policy_version=POLICY_VERSION, **author(actor)))
    await db.execute(agent.update().where(agent.c.id == agent_id).values(eval_suite_id=ident, **modification(actor)))
    await record_audit(db, request, actor, agent_id, "agent:eval-suite", None, dict(suite_id=str(ident), suite_hash=digest))
    await db.commit()
    return dict(id=str(ident), suite_hash=digest)


@router.get("/eval-suites/current", summary="读取当前必测集，业务输入须由维护者脱敏")
async def current_suite(agent_id: PathId, actor: Employee, db: Database):
    read_evidence(actor, agent_id)
    row = await definition(db, agent_id)
    suite = (await db.execute(sa.select(eval_suite).where(common_filter(eval_suite),
        eval_suite.c.id == row["eval_suite_id"], eval_suite.c.agent_id == agent_id))).mappings().one_or_none()
    return dict(id=str(suite["id"]), suite_hash=suite["suite_hash"], cases=suite["cases"]) if suite else None


@router.post("/evaluations", status_code=201, summary="排队执行候选必测集；真实模型用量仍受网关及任务预算约束")
async def evaluate(agent_id: PathId, body: EvaluationInput, actor: Employee, db: Database, request: Request):
    authorize(actor, agent_id)
    require_capability(actor, "agent:run")
    require_resource(actor, "agent", agent_id, "run")
    if not request.app.state.settings.agent_runtime_enabled:
        raise AppError(503, "agent_runtime_disabled", "评测需启用正式执行worker")
    row = await definition(db, agent_id, lock_version=(await definition(db, agent_id))["lock_version"])
    version = (await db.execute(sa.select(agent_version).where(common_filter(agent_version),
        agent_version.c.id == int(body.version_id), agent_version.c.agent_id == agent_id))).mappings().one_or_none()
    suite = (await db.execute(sa.select(eval_suite).where(common_filter(eval_suite),
        eval_suite.c.id == row["eval_suite_id"], eval_suite.c.agent_id == agent_id))).mappings().one_or_none()
    if not version or not suite or not suite["cases"] or suite["policy_version"] != POLICY_VERSION:
        raise AppError(409, "agent_eval_prerequisite", "候选或当前必测集尚未准备")
    verify_readonly_snapshot(version)
    previous = (await db.execute(sa.select(evaluation).where(common_filter(evaluation),
        evaluation.c.executor_user_id == int(actor.id), evaluation.c.request_key == body.request_key))).mappings().one_or_none()
    if previous:
        if (previous["agent_id"] != agent_id or previous["version_id"] != version["id"]
            or previous["suite_id"] != suite["id"]):
            raise AppError(409, "agent_eval_request_conflict", "评测请求号已绑定不同参数")
        return dict(id=str(previous["id"]), status={1: "queued", 2: "passed", 3: "failed"}[previous["status"]], replayed=True)
    ident = identifier()
    await db.execute(evaluation.insert().values(id=ident, agent_id=agent_id, request_key=body.request_key, version_id=version["id"],
        suite_id=suite["id"], artifact_hash=version["artifact_hash"], suite_hash=suite["suite_hash"],
        policy_version=POLICY_VERSION, environment=actor.environment, executor_user_id=int(actor.id), status=1,
        results=dict(cases=[dict(name=case["name"], run_id="0") for case in suite["cases"]]),
        valid_until=await clock(db) + timedelta(hours=24), **author(actor)))
    await record_audit(db, request, actor, agent_id, "agent:evaluate", None, dict(evaluation_id=str(ident)), version["id"])
    await db.commit()
    return dict(id=str(ident), status="queued")


@router.get("/evaluations", summary="按Agent对象权限读取评测结果，不返回其他人的模型上下文")
async def evaluations(agent_id: PathId, actor: Employee, db: Database, page: Page = 1,
    version_id: int | None = Query(None, gt=0, le=2**63-1)):
    read_evidence(actor, agent_id)
    conditions = [common_filter(evaluation), evaluation.c.agent_id == agent_id]
    if version_id:
        conditions.append(evaluation.c.version_id == version_id)
    rows = (await db.execute(sa.select(evaluation).where(*conditions)
        .order_by(evaluation.c.create_date.desc(), evaluation.c.id.desc()).offset((page - 1) * 10).limit(10))).mappings().all()
    total = await db.scalar(sa.select(sa.func.count()).select_from(evaluation).where(*conditions))
    return dict(items=[dict(id=str(row["id"]), version_id=str(row["version_id"]), status=row["status"],
        artifact_hash=row["artifact_hash"], suite_hash=row["suite_hash"], results=row["results"],
        valid_until=iso_date(row["valid_until"])) for row in rows], total=total)


async def catalog_page(actor, db, page, reports, agent_id, name, version_id, version_no, report_id, status, release):
    evidence = capable(actor, "agent:edit") or capable(actor, "agent:publish")
    if reports and not evidence:
        require_capability(actor, "agent:edit")
    a, v, e = agent.c, agent_version.c, evaluation.c
    conditions = [common_filter(agent), common_filter(agent_version)]
    if not actor.admin and not capable(actor, "agent:edit"):
        conditions.append(a.id.in_(visible_ids(actor)))
    if name.strip():
        conditions.append(a.name.contains(name.strip(), autoescape=True))
    for field, value in ((a.id, agent_id), (v.id, version_id), (v.version_no, version_no)):
        if value is not None:
            conditions.append(field == value)
    source = agent.join(agent_version, v.agent_id == a.id)
    history = sa.exists(sa.select(1).where(common_filter(agent_audit), agent_audit.c.agent_id == a.id,
        agent_audit.c.version_id == v.id, agent_audit.c.action == "agent:publish"))
    published = sa.case((v.id == a.published_version_id, 1), (history, 2), else_=0)
    if release is not None:
        conditions.append(published == release)
    columns = [a.id.label("agent_id"), a.name, a.status, a.published_version_id, v.id, v.version_no,
        v.create_date, published.label("release")]
    if evidence:
        now = await clock(db)
        match = sa.and_(common_filter(evaluation), e.agent_id == a.id, e.version_id == v.id)
        if reports:
            source = source.join(evaluation, match)
            if report_id:
                conditions.append(e.id == report_id)
            columns.extend([e.results, e.executor_user_id, e.create_date.label("evaluated_at"), e.modify_date.label("finished_at")])
            if report_id:
                columns.append(eval_suite.c.cases)
        else:
            latest = sa.select(e.id).where(match).order_by(e.create_date.desc(), e.id.desc()).limit(1)
            source = source.outerjoin(evaluation, e.id == latest.correlate(agent, agent_version).scalar_subquery())
        source = source.outerjoin(eval_suite, sa.and_(common_filter(eval_suite), eval_suite.c.agent_id == a.id,
            eval_suite.c.id == e.suite_id))
        valid = sa.and_(e.valid_until > now, e.suite_id == a.eval_suite_id, e.suite_hash == eval_suite.c.suite_hash,
            e.policy_version == POLICY_VERSION, e.environment == actor.environment, e.artifact_hash == v.artifact_hash)
        state = sa.case((e.id.is_(None), 0), (valid, e.status), else_=4)
        columns.extend([state.label("evaluation_status"), e.id.label("report_id"), e.valid_until])
        if status is not None:
            conditions.append(state == status)
    query = sa.select(*columns).select_from(source).where(*conditions)
    total = await db.scalar(sa.select(sa.func.count()).select_from(source).where(*conditions))
    order = (e.create_date.desc(), e.id.desc()) if reports else (v.create_date.desc(), v.version_no.desc(), v.id.desc())
    rows = (await db.execute(query.order_by(*order).offset((page - 1) * 10).limit(10))).mappings()
    items = []
    for row in rows:
        item = dict(id=str(row["id"]), agent_id=str(row["agent_id"]), name=row["name"], version_no=row["version_no"],
            published_version_id=str(row["published_version_id"]), release=row["release"], status=row["status"],
            created_at=iso_date(row["create_date"]), evaluation_status=row.get("evaluation_status"))
        if row.get("report_id"):
            item.update(report_id=str(row["report_id"]), valid_until=iso_date(row["valid_until"]))
        if reports:
            item.update(results=row["results"], evaluated_at=iso_date(row["evaluated_at"]))
            if report_id:
                item["cases"] = row["cases"] or []
                if row["executor_user_id"] == int(actor.id):
                    item["costs"] = await report_costs(db, actor, row)
                if row["evaluation_status"] in (2, 3):
                    item["duration_seconds"] = max(0, int((row["finished_at"] - row["evaluated_at"]).total_seconds()))
        items.append(item)
    return dict(items=items, total=total)


async def report_costs(db, actor, row):
    # 只返回发起人本人的评测用量，不返回模型上下文。
    run_ids = [int(case["run_id"]) for case in row["results"]["cases"] if case.get("run_id", "0") != "0"]
    if not run_ids:
        return []
    runs, ops, usage = agent_run.c, operation.c, usage_attempt.c
    amounts = await db.execute(sa.select(runs.id, usage.currency, usage.cost_amount, usage.status)
        .select_from(agent_run.join(operation, ops.run_id == runs.id).join(usage_attempt, usage.id == ops.attempt_id))
        .where(common_filter(agent_run), common_filter(operation), common_filter(usage_attempt),
            runs.run_mode == 3, runs.initiator_user_id == int(actor.id), runs.agent_id == row["agent_id"],
            runs.agent_version_id == row["id"], runs.id.in_(run_ids)).order_by(runs.id, usage.id))
    return [dict(run_id=str(run_id), currency=currency, amount=str(amount or 0), pending=status == 1)
        for run_id, currency, amount, status in amounts]


def require_gate(proof, *, artifact_hash, suite_id, suite_hash, environment, now):
    if (not proof or proof["status"] != 2 or proof["artifact_hash"] != artifact_hash
        or proof["suite_id"] != suite_id or proof["suite_hash"] != suite_hash
        or proof["policy_version"] != POLICY_VERSION or proof["environment"] != environment or proof["valid_until"] <= now
        or not (proof["results"] or {}).get("cases")
        or any(item.get("passed") is not True for item in proof["results"]["cases"])):
        raise AppError(409, "agent_release_gate_failed", "评测未通过、已过期或不匹配当前产物、评测集、策略及环境")


@router.post("/publish", summary="评测门禁通过后原子切换发布版本；旧版本回滚同样重新核对门禁")
async def publish(agent_id: PathId, body: ReleaseInput, actor: Employee, db: Database, request: Request):
    authorize(actor, agent_id, publish=True)
    row = await definition(db, agent_id, lock_version=body.lock_version)
    version = (await db.execute(sa.select(agent_version).where(common_filter(agent_version),
        agent_version.c.id == int(body.version_id), agent_version.c.agent_id == agent_id))).mappings().one_or_none()
    suite = (await db.execute(sa.select(eval_suite).where(common_filter(eval_suite), eval_suite.c.id == row["eval_suite_id"],
        eval_suite.c.agent_id == agent_id))).mappings().one_or_none()
    if not version or not suite:
        raise AppError(409, "agent_release_gate_failed", "发布产物或评测集不存在")
    verify_readonly_snapshot(version)
    now = await clock(db)
    query = sa.select(evaluation).where(common_filter(evaluation), evaluation.c.agent_id == agent_id,
        evaluation.c.version_id == version["id"])
    if body.evaluation_id:
        query = query.where(evaluation.c.id == int(body.evaluation_id))
    else:
        query = query.where(evaluation.c.status == 2, evaluation.c.artifact_hash == version["artifact_hash"],
            evaluation.c.suite_id == suite["id"], evaluation.c.suite_hash == suite["suite_hash"],
            evaluation.c.policy_version == POLICY_VERSION, evaluation.c.environment == actor.environment,
            evaluation.c.valid_until > now)
    proof = (await db.execute(query.order_by(evaluation.c.id.desc()).limit(1))).mappings().one_or_none()
    require_gate(proof, artifact_hash=version["artifact_hash"], suite_id=suite["id"], suite_hash=suite["suite_hash"],
        environment=actor.environment, now=now)
    expected_names = [case["name"] for case in suite["cases"]]
    result_names = [case.get("name") for case in proof["results"]["cases"]]
    if result_names != expected_names:
        raise AppError(409, "agent_release_gate_failed", "评测报告未完整覆盖当前用例集")
    executor = await request.app.state.internal_client.get_key_principal(proof["executor_user_id"])
    require_capability(executor, "agent:run")
    require_capability(executor, "model:invoke")
    require_resource(executor, "agent", agent_id, "run")
    from blm_ai_platform.platform_gateway.agent_coordination import resolve_members
    await resolve_members(db, executor, version["artifact"].get("coordination", {}).get("nodes"))
    from blm_ai_platform.platform_gateway.access_models import model_product
    from blm_ai_platform.platform_gateway.invocation import resolve_grant
    from blm_ai_platform.platform_gateway.agent_policy import workflow_models
    for product_id, route_id in sorted(workflow_models(version["artifact"]).items()):
        product = (await db.execute(sa.select(model_product).where(common_filter(model_product),
            model_product.c.id == int(product_id)).with_for_update())).mappings().one_or_none()
        if not product:
            raise AppError(409, "agent_model_changed", "固定模型已不可用")
        _, route = await resolve_grant(db, executor, product, locked=True)
        if str(route["id"]) != route_id:
            raise AppError(409, "agent_model_changed", "评测身份的当前模型路由已变化")
    # 发布时再次检查当前只读工具契约；模型路由完整资格由执行时复核
    from blm_ai_platform.mcp_gateway.business_api import active_api_tools
    tools = {item.name: item for item in await active_api_tools(db, request.app.state.settings)}
    for item in version["artifact"]["tools"]:
        if item["name"] not in tools or canonical_hash(tools[item["name"]].model_dump(mode="json")) != item["contract_hash"]:
            raise AppError(409, "agent_tool_changed", "发布时工具契约已变化，需重新评测")
    await db.execute(agent.update().where(agent.c.id == agent_id).values(published_version_id=version["id"], status=1,
        **modification(actor)))
    await record_audit(db, request, actor, agent_id, "agent:publish", dict(version_id=str(row["published_version_id"])),
        dict(version_id=str(version["id"]), evaluation_id=str(proof["id"]), reason=body.reason), version["id"])
    await db.commit()
    return dict(published_version_id=str(version["id"]), lock_version=body.lock_version + 1)


@router.post("/disable", summary="停止接收新任务，保留版本与存量运行")
async def disable(agent_id: PathId, body: DisableInput, actor: Employee, db: Database, request: Request):
    authorize(actor, agent_id, publish=True)
    await definition(db, agent_id, lock_version=body.lock_version)
    await db.execute(agent.update().where(agent.c.id == agent_id).values(status=2, **modification(actor)))
    await record_audit(db, request, actor, agent_id, "agent:disable", None, dict(reason=body.reason))
    await db.commit()
    return dict(lock_version=body.lock_version + 1)


async def process_evaluations(request, *, limit=10):
    factory = request.app.state.storage.session_factory
    async with factory() as db:
        ids = list((await db.scalars(sa.select(evaluation.c.id).where(common_filter(evaluation),
            evaluation.c.status == 1).order_by(evaluation.c.id).limit(limit))).all())
    for ident in ids:
        async with factory.begin() as db:
            item = (await db.execute(sa.select(evaluation).where(evaluation.c.id == ident).with_for_update(skip_locked=True))).mappings().one_or_none()
            if not item or item["status"] != 1:
                continue
            suite = (await db.execute(sa.select(eval_suite).where(eval_suite.c.id == item["suite_id"]))).mappings().one()
            current = await db.scalar(sa.select(agent.c.eval_suite_id).where(common_filter(agent), agent.c.id == item["agent_id"]))
            results = dict(item["results"])
            cases = [dict(value) for value in results["cases"]]
            if item["valid_until"] <= await clock(db) or current != item["suite_id"]:
                await db.execute(evaluation.update().where(evaluation.c.id == ident).values(status=3,
                    results={**results, "error_code": "agent_evaluation_expired"}))
                continue
            try:
                actor = await request.app.state.internal_client.get_key_principal(item["executor_user_id"])
                authorize(actor, item["agent_id"])
                require_capability(actor, "agent:run")
                require_resource(actor, "agent", item["agent_id"], "run")
            except AppError as error:
                if error.status_code >= 500:
                    raise
                await db.execute(evaluation.update().where(evaluation.c.id == ident).values(status=3,
                    results={**results, "error_code": error.code}))
                continue
            for index, (case, result) in enumerate(zip(suite["cases"], cases, strict=True)):
                if "passed" in result:
                    continue
                if result["run_id"] == "0":
                    task = await RunStore(factory, run_mode=3).submit_sandbox(agent_id=item["agent_id"],
                        version_id=item["version_id"], initiator_user_id=int(actor.id), department_id=int(actor.department_id),
                        request_key=f"eval_{ident}_{index}", request=case["request"], _evaluation=True)
                    result["run_id"] = task["id"]
                    break
                run = (await db.execute(sa.select(agent_run).where(agent_run.c.id == int(result["run_id"]),
                    common_filter(agent_run)))).mappings().one()
                if run["status"] in {1, 2}:
                    break
                calls = (await db.execute(sa.select(operation).where(common_filter(operation), operation.c.run_id == run["id"]))).mappings().all()
                answers = [call["output"]["answer"] for call in calls if call["kind"] == "round" and call["status"] == 2
                    and not call["output"]["more"]]
                tools = sorted(call["function"]["name"] for value in calls if value["kind"] == "model" and value["status"] == 2
                    for call in value["output"]["calls"])
                for call in calls:
                    if call["kind"] == "round" and call["status"] == 2 and not call["output"]["more"]:
                        tools.extend((call["output"].get("state") or {}).get("direct_tools", []))
                tools.sort()
                expected_tools = sorted(case["expected_tools"])
                outcome_matches = (
                    run["status"] == 4 and run["error_code"] == case["expected_error"] if case["expected_error"]
                    else run["status"] == 3 and bool(answers) and case["expected_text"] in answers[-1]
                )
                result.update(passed=outcome_matches and tools == expected_tools, error_code=run["error_code"])
                if not result["passed"]:
                    result["assertions"] = {
                        "outcome_matches": outcome_matches, "expected_error": case["expected_error"],
                        "expected_tools": expected_tools, "actual_tools": tools,
                    }
                break
            status = 2 if all(case.get("passed") is True for case in cases) else 3 if any(case.get("passed") is False for case in cases) else 1
            await db.execute(evaluation.update().where(evaluation.c.id == ident).values(status=status,
                results={**results, "cases": cases}))
