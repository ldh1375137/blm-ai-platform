"""沙箱任务的持久调度、租约与终态收尾，不执行模型或外部业务操作"""

from dataclasses import dataclass
from datetime import timedelta
import re
import secrets

import sqlalchemy as sa
from sqlalchemy.dialects.mysql import insert

from blm_ai_platform.platform_gateway.agent_models import agent, agent_version
from blm_ai_platform.platform_gateway.agent_runtime_models import agent_event, agent_outbox, agent_run
from blm_ai_platform.platform_gateway.agents import canonical_hash
from blm_ai_platform.platform_gateway.agent_schemas import AgentDraft
from blm_ai_platform.shared.db.schema import BUSINESS_TOOL_CONFIG_REVISIONS
from blm_ai_platform.shared.errors import AppError


def identifier():
    return secrets.randbelow(2**63 - 1) + 1


@dataclass(frozen=True)
class Lease:
    run_id: int
    owner: str
    fence_token: int


async def clock(db):
    return await db.scalar(sa.select(sa.func.utc_timestamp(6)))


async def require_schema(db):
    if await db.scalar(sa.text("SELECT version_num FROM alembic_version")) not in {"20261228_0030", "20261228_0031", "20261228_0032", "20261229_0033", "20261230_0034", *BUSINESS_TOOL_CONFIG_REVISIONS}:
        raise AppError(503, "agent_runtime_migration_required", "Agent调度需先完成0030迁移")


class RunStore:
    def __init__(self, session_factory, *, run_mode=2):
        self.sessions = session_factory
        if run_mode not in {1, 2, 3}:
            raise ValueError("不支持的任务模式")
        self.run_mode = run_mode

    async def submit_sandbox(self, *, agent_id, version_id, initiator_user_id, request_key, request,
        department_id=0, _formal=False, _evaluation=False, trace_id="", request_id="", conversation_id=0, chat_input=None):
        """入口负责主体与对象授权；固定沙箱不调用模型或业务工具"""
        if (any(type(value) is not int or not 0 < value < 2**63 for value in (agent_id, version_id, initiator_user_id))
            or not isinstance(request_key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", request_key)
            or not isinstance(request, str) or not request.strip() or len(request) > 8000):
            raise AppError(422, "agent_run_input_invalid", "任务标识、幂等键或输入无效")
        async with self.sessions.begin() as db:
            await require_schema(db)
            definition = (await db.execute(sa.select(agent).where(agent.c.id == agent_id,
                agent.c.tenant_id == 0, agent.c.is_deleted == 0).with_for_update())).first()
            version = (await db.execute(sa.select(agent_version).where(agent_version.c.id == version_id,
                agent_version.c.agent_id == agent_id, agent_version.c.tenant_id == 0,
                agent_version.c.is_deleted == 0))).mappings().one_or_none()
            if not definition or not version or version["schema_version"] != 1:
                raise AppError(409, "agent_version_unavailable", "候选版本不存在或结构版本不支持")
            if _formal and (definition._mapping["status"] != 1 or definition._mapping["published_version_id"] != version_id):
                raise AppError(409, "agent_not_published", "正式任务只能使用当前已发布版本")
            artifact = version["artifact"]
            if (not artifact or canonical_hash(artifact) != version["artifact_hash"]
                or artifact.get("graph", {}).get("template") != "readonly-tools-v1"
                or artifact.get("graph", {}).get("writes_enabled") is not False):
                raise AppError(409, "agent_artifact_invalid", "候选产物摘要或模板无效")
            limits = AgentDraft(limits=artifact["limits"]).limits
            if limits.run_timeout_seconds is None:
                raise AppError(409, "agent_limits_missing", "候选缺少任务时限")
            now = await clock(db)
            ident = identifier()
            values = dict(id=ident, agent_id=agent_id, agent_version_id=version_id,
                artifact_hash=version["artifact_hash"], initiator_user_id=initiator_user_id,
                department_id=department_id, source="evaluation" if _evaluation else "chat" if conversation_id else "web" if _formal else "sandbox",
                run_mode=3 if _evaluation else 1 if _formal else 2,
                request_key=request_key, input=chat_input or dict(request=request),
                status=1, deadline_at=now + timedelta(seconds=limits.run_timeout_seconds),
                create_user_id=initiator_user_id, create_user_name="sandbox")
            if _formal or _evaluation:
                values.update(trace_id=trace_id or secrets.token_hex(16), request_id=request_id or secrets.token_hex(16), conversation_id=conversation_id,
                    budget_subject_id=initiator_user_id)
            statement = insert(agent_run).values(**values)
            await db.execute(statement.on_duplicate_key_update(lock_version=agent_run.c.lock_version))
            row = (await db.execute(sa.select(agent_run).where(agent_run.c.tenant_id == 0,
                agent_run.c.initiator_user_id == initiator_user_id, agent_run.c.request_key == request_key)
                .with_for_update())).mappings().one()
            if any(row[key] != values[key] for key in ("agent_id", "agent_version_id", "artifact_hash", "input", "run_mode")):
                raise AppError(409, "agent_request_key_conflict", "幂等键对应的任务参数已变化")
            if row["id"] == ident and conversation_id and _formal:
                from blm_ai_platform.platform_gateway.chat_models import conversation
                chat = (await db.execute(sa.select(conversation).where(conversation.c.id == conversation_id,
                    conversation.c.tenant_id == 0, conversation.c.is_deleted == 0,
                    conversation.c.owner_user_id == initiator_user_id).with_for_update())).mappings().one_or_none()
                if not chat or chat["active_run_id"]:
                    raise AppError(409, "chat_unavailable", "会话不可用或仍在生成")
                config = dict(request_mode=row["input"].get("request_mode", "agent"), execution_mode="agent",
                              agent_id=str(agent_id), agent_name=artifact["name"], version_no=version["version_no"],
                              run_id=str(ident), model=(chat["chat_config"] or {}).get("model", ""))
                changes = dict(chat_config=config, modify_date=now, lock_version=chat["lock_version"] + 1)
                if chat["title"] == "新对话":
                    changes["title"] = request.strip().replace("\n", " ")[:40]
                await db.execute(conversation.update().where(conversation.c.id == conversation_id).values(**changes))
            if row["id"] == ident:
                event_id = await self._event(db, row, "run.created", {})
                await db.execute(agent_outbox.insert().values(id=identifier(), run_id=ident,
                    event_id=event_id, topic="agent.run.ready", payload=dict(run_id=str(ident))))
            return dict(id=str(row["id"]), replayed=row["id"] != ident)

    async def _event(self, db, row, event_type, payload):
        sequence = row["event_sequence"] + 1
        ident = identifier()
        await db.execute(agent_event.insert().values(id=ident, run_id=row["id"], sequence=sequence,
            event_type=event_type, payload=payload, create_user_id=row["initiator_user_id"]))
        await db.execute(agent_run.update().where(agent_run.c.id == row["id"]).values(
            event_sequence=sequence, lock_version=agent_run.c.lock_version + 1))
        return ident

    async def claim(self, owner, *, lease_seconds=30):
        if not isinstance(owner, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", owner) or type(lease_seconds) is not int or not 1 <= lease_seconds <= 300:
            raise AppError(422, "agent_lease_invalid", "租约参数无效")
        async with self.sessions.begin() as db:
            await require_schema(db)
            now = await clock(db)
            row = (await db.execute(sa.select(agent_run).where(agent_run.c.tenant_id == 0,
                agent_run.c.is_deleted == 0, agent_run.c.run_mode == self.run_mode, agent_run.c.cancel_requested == 0,
                agent_run.c.deadline_at > now, sa.or_(agent_run.c.status == 1,
                    sa.and_(agent_run.c.status == 2, agent_run.c.lease_until <= now)))
                .order_by(agent_run.c.id).limit(1).with_for_update(skip_locked=True))).mappings().one_or_none()
            if row is None:
                return None
            token = row["fence_token"] + 1
            await db.execute(agent_run.update().where(agent_run.c.id == row["id"]).values(status=2,
                lease_owner=owner, fence_token=token, lease_until=min(row["deadline_at"], now + timedelta(seconds=lease_seconds))))
            await self._event(db, row, "run.started", dict(fence_token=token, resumed=row["status"] == 2))
            return Lease(row["id"], owner, token)

    async def _owned(self, db, lease):
        await require_schema(db)
        row = (await db.execute(sa.select(agent_run).where(agent_run.c.id == lease.run_id,
            agent_run.c.tenant_id == 0, agent_run.c.is_deleted == 0).with_for_update())).mappings().one_or_none()
        now = await clock(db)
        if (not row or row["status"] != 2 or row["run_mode"] != self.run_mode or row["cancel_requested"]
            or row["lease_owner"] != lease.owner or row["fence_token"] != lease.fence_token
            or row["lease_until"] <= now or row["deadline_at"] <= now):
            raise AppError(409, "agent_lease_lost", "任务租约已失效，旧执行者不得提交")
        return row, now

    async def renew(self, lease, *, lease_seconds=30):
        if type(lease_seconds) is not int or not 1 <= lease_seconds <= 300:
            raise AppError(422, "agent_lease_invalid", "租约参数无效")
        async with self.sessions.begin() as db:
            row, now = await self._owned(db, lease)
            await db.execute(agent_run.update().where(agent_run.c.id == lease.run_id).values(
                lease_until=min(row["deadline_at"], now + timedelta(seconds=lease_seconds))))

    async def finish(self, lease, *, error_code=""):
        if not isinstance(error_code, str) or error_code and not re.fullmatch(r"[a-z][a-z0-9_]{0,99}", error_code):
            raise AppError(422, "agent_error_invalid", "仅允许受控错误码")
        async with self.sessions.begin() as db:
            row, now = await self._owned(db, lease)
            unknown = error_code in {"agent_operation_unknown", "agent_service_unavailable"}
            await db.execute(agent_run.update().where(agent_run.c.id == lease.run_id).values(
                status=8 if unknown else 4 if error_code else 3, error_code=error_code, lease_owner="", lease_until=now))
            await self._event(db, row, "run.reconciling" if unknown else "run.failed" if error_code else "run.completed", dict(error_code=error_code))

    async def claim_outbox(self, *, batch_size=20, retry_seconds=30, max_attempts=20):
        if any(type(v) is not int or not 1 <= v <= upper for v, upper in
            [(batch_size, 100), (retry_seconds, 300), (max_attempts, 100)]):
            raise AppError(422, "agent_outbox_limits_invalid", "调度批次及重试参数无效")
        async with self.sessions.begin() as db:
            await require_schema(db)
            now = await clock(db)
            rows = (await db.execute(sa.select(agent_outbox).where(agent_outbox.c.tenant_id == 0,
                agent_outbox.c.is_deleted == 0, agent_outbox.c.status.in_([0, 1]), agent_outbox.c.next_attempt_at <= now)
                .order_by(agent_outbox.c.next_attempt_at, agent_outbox.c.id).limit(batch_size)
                .with_for_update(skip_locked=True))).mappings().all()
            messages = []
            for row in rows:
                if row["retry_count"] >= max_attempts:
                    await db.execute(agent_outbox.update().where(agent_outbox.c.id == row["id"]).values(status=3))
                    continue
                token = row["lock_version"] + 1
                await db.execute(agent_outbox.update().where(agent_outbox.c.id == row["id"]).values(
                    status=1, retry_count=row["retry_count"] + 1, lock_version=token,
                    next_attempt_at=now + timedelta(seconds=retry_seconds)))
                messages.append(dict(id=row["id"], run_id=row["run_id"], token=token, payload=row["payload"]))
            return messages

    async def acknowledge(self, message_id, token):
        async with self.sessions.begin() as db:
            await require_schema(db)
            now = await clock(db)
            result = await db.execute(agent_outbox.update().where(agent_outbox.c.id == message_id,
                agent_outbox.c.tenant_id == 0, agent_outbox.c.is_deleted == 0,
                agent_outbox.c.status == 1, agent_outbox.c.lock_version == token,
                agent_outbox.c.next_attempt_at > now).values(status=2))
            return result.rowcount == 1

    async def reconcile(self, *, batch_size=100):
        """有界收尾已取消或超时的沙箱任务，状态和事件同事务提交"""
        if type(batch_size) is not int or not 1 <= batch_size <= 100:
            raise AppError(422, "agent_batch_invalid", "收尾批次无效")
        async with self.sessions.begin() as db:
            await require_schema(db)
            now = await clock(db)
            rows = (await db.execute(sa.select(agent_run).where(agent_run.c.tenant_id == 0,
                agent_run.c.is_deleted == 0, agent_run.c.run_mode == self.run_mode, agent_run.c.status.in_([1, 2]),
                sa.or_(agent_run.c.cancel_requested == 1, agent_run.c.deadline_at <= now))
                .order_by(agent_run.c.id).limit(batch_size).with_for_update(skip_locked=True))).mappings().all()
            for row in rows:
                cancelled = bool(row["cancel_requested"])
                code = "agent_run_cancelled" if cancelled else "agent_run_timeout"
                await db.execute(agent_run.update().where(agent_run.c.id == row["id"]).values(
                    status=5 if cancelled else 4, error_code=code, lease_owner="", lease_until=now,
                    fence_token=row["fence_token"] + 1))
                await self._event(db, row, "run.cancelled" if cancelled else "run.failed", dict(error_code=code))
            return len(rows)
