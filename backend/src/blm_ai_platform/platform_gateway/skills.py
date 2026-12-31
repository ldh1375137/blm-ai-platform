"""管理员维护技能，员工按角色选择已发布版本，技能不授予业务或模型权限"""

from typing import Annotated

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from blm_ai_platform.platform_gateway.access import (
    Database, Employee, Page, PathId, author, common_filter, iso_date, modification,
)
from blm_ai_platform.platform_gateway.invocation import identifier
from blm_ai_platform.platform_gateway.skill_models import skill, skill_audit, skill_version
from blm_ai_platform.shared.browser_auth import protect_browser_request
from blm_ai_platform.shared.context import get_request_context
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.authorization import capable, require_capability,log_users,log_allowed

router = APIRouter(prefix="/api/v1/skills", tags=["skills"], dependencies=[Depends(protect_browser_request)])


class SkillInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    code: str = Field(pattern=r"^[a-z][a-z0-9-]{0,63}$")
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=1000)
    instructions: str = Field(min_length=1, max_length=8000)
    tools: list[Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]] = Field(default_factory=list, max_length=64)
    example: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def content_required(self):
        if any(not getattr(self, key).strip() for key in ("name", "description", "instructions")):
            raise ValueError("名称、用途和任务说明不能为空")
        if len(set(self.tools)) != len(self.tools):
            raise ValueError("工具不能重复")
        return self


class SkillEditInput(SkillInput):
    version: int = Field(ge=0)


class SkillVersionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    version: int = Field(ge=0)


def visible_to(actor):
    if actor.admin:
        return sa.true()
    return skill.c.id.in_([int(item["resource_id"]) for item in actor.resource_access
        if item["resource_type"] == "skill" and item["action"] == "use" and item["environment"] == actor.environment])


async def require_skill(db, skill_id, *, version=None):
    row = (await db.execute(sa.select(skill).where(common_filter(skill), skill.c.id == skill_id)
        .with_for_update())).mappings().one_or_none()
    if row is None:
        raise AppError(404, "skill_missing", "Skill不存在")
    if version is not None and row["lock_version"] != version:
        raise AppError(409, "skill_changed", "Skill已变化，请刷新后重试")
    return row


async def record_audit(db, request, actor, skill_id, action, details):
    await db.execute(skill_audit.insert().values(id=identifier(), skill_id=skill_id, action=action,
        request_id=get_request_context(request).request_id, details=details, **author(actor)))


async def tool_options(request, db):
    from blm_ai_platform.mcp_gateway.business_api import active_api_tools
    return [dict(name=t.name,title=t.title or t.name) for t in await active_api_tools(db, request.app.state.settings)]


async def linked_tools(request, db, actor, names):
    if not names:
        return []
    return [tool for tool in await tool_options(request, db)
            if tool["name"] in names and tool["title"] != tool["name"]
            and (capable(actor, "skill:edit") or capable(actor, "tool:" + tool["name"] + ":call"))]


async def check_tools(request, db, names):
    # 空范围继承运行时目录，保存及发布不依赖MCP在线
    if not names:
        return
    available = {item["name"] for item in await tool_options(request, db)}
    if set(names) - available:
        raise AppError(409, "skill_tools_unavailable", "所选工具已不可用，请重新选择")


@router.get("/options", summary="管理员读取可选只读工具和启用角色")
async def options(actor: Employee, request: Request, db: Database, include_tools: bool = True):
    require_capability(actor, "skill:edit")
    roles = []
    return dict(tools=await tool_options(request, db) if include_tools else [], roles=roles)


@router.get("/available", summary="员工读取有权使用的已发布Skill")
async def available(actor: Employee, db: Database, page: Page = 1,
    query: Annotated[str, Query(max_length=100)] = ""):
    published = skill.join(skill_version, skill.c.published_version_id == skill_version.c.id)
    conditions = [common_filter(skill), skill.c.status == 1, visible_to(actor),
        common_filter(skill_version), skill_version.c.skill_id == skill.c.id]
    if query.strip():
        conditions.append(skill_version.c.snapshot["name"].as_string().startswith(query.strip(), autoescape=True))
    total = await db.scalar(sa.select(sa.func.count()).select_from(published).where(*conditions))
    rows = (await db.execute(sa.select(skill_version.c.snapshot).select_from(published).where(*conditions)
        .order_by(skill.c.id.desc()).offset((page - 1) * 10).limit(10))).scalars().all()
    return dict(items=rows, total=total, page=page, page_size=10)


def draft_changed(row, snapshot):
    return any(row[field] != snapshot.get(field) for field in SkillInput.model_fields)


@router.get("", summary="管理员分页查看Skill草稿及发布状态")
async def management(actor: Employee, db: Database, page: Page = 1,
    query: Annotated[str, Query(max_length=100)] = ""):
    require_capability(actor, "skill:read")
    conditions = [common_filter(skill)]
    if query.strip():
        conditions.append(skill.c.name.contains(query.strip(), autoescape=True))
    total = await db.scalar(sa.select(sa.func.count()).select_from(skill).where(*conditions))
    rows = (await db.execute(sa.select(skill, skill_version.c.snapshot).select_from(skill.outerjoin(
        skill_version, sa.and_(skill_version.c.id == skill.c.published_version_id,
            skill_version.c.skill_id == skill.c.id, common_filter(skill_version))))
        .where(*conditions).order_by(skill.c.id.desc())
        .offset((page - 1) * 10).limit(10))).mappings().all()
    return dict(items=[dict(id=str(row["id"]), code=row["code"], name=row["name"], description=row["description"],
        status=row["status"], version=row["lock_version"], published_version=row["version_number"],
        pending=row["status"] == 1 and draft_changed(row, row["snapshot"] or {}),
        updated_at=iso_date(row["modify_date"])) for row in rows], total=total, page=page, page_size=10)


@router.get("/available/{skill_id}", summary="员工查看有权使用的Skill发布内容")
async def available_detail(skill_id: PathId, actor: Employee, db: Database, request: Request, references: bool = False):
    snapshot = await execution_skill(db, actor, skill_id)
    if references:
        return {**snapshot, "linked_tools": await linked_tools(request, db, actor, snapshot.get("tools", []))}
    return snapshot


@router.post("", summary="管理员创建Skill草稿", status_code=201)
async def create(body: SkillInput, actor: Employee, db: Database, request: Request, publish_now: bool = False):
    require_capability(actor, "skill:edit")
    if publish_now:
        require_capability(actor, "skill:publish")
    await check_tools(request, db, body.tools)
    skill_id = identifier()
    await db.execute(skill.insert().values(id=skill_id, **body.model_dump(), **author(actor)))
    await record_audit(db, request, actor, skill_id, "skill:create", dict(
        changes={key: dict(before=None, after=value) for key, value in body.model_dump().items()}))
    if publish_now:
        await publish_version(db, request, actor, skill_id, body, status=0, previous=0)
    await db.commit()
    return dict(id=str(skill_id))


@router.get("/audits", summary="按可见范围查询全部Skill操作日志")
async def all_audits(actor: Employee, db: Database, page: Page = 1,
    request_id: Annotated[str, Query(max_length=100)] = "", action: Annotated[str, Query(max_length=100)] = "",
    query: Annotated[str, Query(max_length=100)] = ""):
    require_capability(actor, "skill:read")
    require_capability(actor, "log:metadata:read")
    conditions = []
    if request_id.strip():
        conditions.append(skill_audit.c.request_id == request_id.strip())
    if action.strip():
        conditions.append(skill_audit.c.action == action.strip())
    if query.strip():
        conditions.append(skill.c.name.contains(query.strip(), autoescape=True))
    return await audit_page(db, actor, page, conditions)


@router.get("/{skill_id}", summary="管理员查看草稿")
async def detail(skill_id: PathId, actor: Employee, db: Database, request: Request, references: bool = False):
    require_capability(actor, "skill:read")
    row = await require_skill(db, skill_id)
    roles=[]
    result = dict(id=str(row["id"]), **{key: row[key] for key in SkillInput.model_fields},
        status=row["status"], version=row["lock_version"], published_version=row["version_number"], role_ids=[str(value) for value in roles])
    if references:
        result["linked_tools"] = await linked_tools(request, db, actor, row["tools"])
    return result


@router.put("/{skill_id}", summary="管理员修改草稿，不改变已发布内容")
async def edit(skill_id: PathId, body: SkillEditInput, actor: Employee, db: Database, request: Request, publish_now: bool = False):
    require_capability(actor, "skill:edit")
    if publish_now:
        require_capability(actor, "skill:publish")
    await check_tools(request, db, body.tools)
    row = await require_skill(db, skill_id, version=body.version)
    if body.code != row["code"]:
        raise AppError(422, "skill_code_immutable", "Skill编码创建后不可修改")
    await db.execute(skill.update().where(skill.c.id == skill_id).values(
        **body.model_dump(exclude={"version"}), **modification(actor)))
    await record_audit(db, request, actor, skill_id, "skill:edit", dict(draft_version=body.version + 1,
        changes={key: dict(before=row[key], after=value) for key, value in body.model_dump(exclude={"version"}).items()
            if row[key] != value}))
    if publish_now:
        await publish_version(db, request, actor, skill_id, SkillInput.model_validate(body.model_dump(exclude={"version"})),
                              status=row["status"], previous=row["version_number"])
    await db.commit()
    return dict(version=body.version + (2 if publish_now else 1))


@router.post("/{skill_id}/publish", summary="管理员发布不可变版本并启用Skill")
async def publish(skill_id: PathId, body: SkillVersionInput, actor: Employee, db: Database, request: Request):
    require_capability(actor, "skill:publish")
    row = await require_skill(db, skill_id, version=body.version)
    await check_tools(request, db, row["tools"] or [])
    # 种子草稿和在线编辑遵循相同的内容约束
    content = SkillInput.model_validate({key: row[key] for key in SkillInput.model_fields})
    await publish_version(db, request, actor, skill_id, content, status=row["status"], previous=row["version_number"])
    await db.commit()
    return dict(version=body.version + 1, published_version=row["version_number"] + 1)


async def publish_version(db, request, actor, skill_id, content, *, status, previous):
    if status == 1:
        snapshot = await db.scalar(sa.select(skill_version.c.snapshot).where(common_filter(skill_version),
            skill_version.c.skill_id == skill_id, skill_version.c.version == previous))
        if snapshot and not draft_changed(content.model_dump(), snapshot):
            raise AppError(409, "skill_unchanged", "内容与已发布版本一致，无需重复发布")
    version_id, number = identifier(), previous + 1
    snapshot = dict(id=str(skill_id), version_id=str(version_id), version=number, **content.model_dump())
    await db.execute(skill_version.insert().values(id=version_id, skill_id=skill_id, version=number,
        snapshot=snapshot, **author(actor)))
    await db.execute(skill.update().where(skill.c.id == skill_id).values(status=1, published_version_id=version_id,
        version_number=number, **modification(actor)))
    await record_audit(db, request, actor, skill_id, "skill:publish", dict(version=number, version_id=str(version_id),
        changes=dict(status=dict(before=status, after=1),
            published_version=dict(before=previous, after=number))))


@router.post("/{skill_id}/disable", summary="停用Skill，禁止新运行，保留历史版本和既有运行")
async def disable(skill_id: PathId, body: SkillVersionInput, actor: Employee, db: Database, request: Request):
    require_capability(actor, "skill:publish")
    row = await require_skill(db, skill_id, version=body.version)
    await db.execute(skill.update().where(skill.c.id == skill_id).values(status=2, **modification(actor)))
    await record_audit(db, request, actor, skill_id, "skill:disable", dict(
        changes=dict(status=dict(before=row["status"], after=2))))
    await db.commit()
    return dict(version=body.version + 1)


@router.get("/{skill_id}/versions", summary="管理员分页查看不可变发布内容")
async def versions(skill_id: PathId, actor: Employee, db: Database, page: Page = 1):
    require_capability(actor, "skill:read")
    await require_skill(db, skill_id)
    conditions = [common_filter(skill_version), skill_version.c.skill_id == skill_id]
    total = await db.scalar(sa.select(sa.func.count()).select_from(skill_version).where(*conditions))
    rows = (await db.execute(sa.select(skill_version).where(*conditions).order_by(skill_version.c.version.desc())
        .offset((page - 1) * 10).limit(10))).mappings().all()
    return dict(items=[dict(**row["snapshot"], created_at=iso_date(row["create_date"])) for row in rows],
        total=total, page=page, page_size=10)


@router.get("/{skill_id}/audits", summary="管理员分页查看Skill修改日志")
async def audits(skill_id: PathId, actor: Employee, db: Database, page: Page = 1):
    require_capability(actor, "log:metadata:read")
    await require_skill(db, skill_id)
    return await audit_page(db, actor, page, [skill_audit.c.skill_id == skill_id])


async def audit_page(db, actor, page, conditions):
    # 保留逻辑删除后的历史日志。
    source = skill_audit.join(skill, sa.and_(skill.c.id == skill_audit.c.skill_id, skill.c.tenant_id == skill_audit.c.tenant_id))
    conditions.append(common_filter(skill_audit))
    users=log_users(actor,"metadata")
    if "*" not in users:conditions.append(skill_audit.c.create_user_id.in_([int(actor.id)]+[int(v) for v in users if v.isdigit()]))
    total = await db.scalar(sa.select(sa.func.count()).select_from(source).where(*conditions))
    rows = (await db.execute(sa.select(skill_audit, skill.c.name).select_from(source).where(*conditions).order_by(skill_audit.c.create_date.desc(),
        skill_audit.c.id.desc()).offset((page - 1) * 10).limit(10))).mappings().all()
    return dict(items=[dict(id=str(row["id"]), skill_name=row["name"], action=row["action"], actor=row["create_user_name"],
        created_at=iso_date(row["create_date"]), request_id=row["request_id"], details=row["details"] if log_allowed(actor,"content",row["create_user_id"]) else {"redacted":True}) for row in rows],
        total=total, page=page, page_size=10)


async def execution_skill(db, actor, skill_id):
    """提交运行时固定已发布内容，草稿编辑和后续发布不改变本次任务"""
    from blm_ai_platform.shared.authorization import require_resource
    require_resource(actor, "skill", skill_id, "use")
    require_capability(actor, "skill:read")
    await require_skill(db, skill_id)
    row = (await db.execute(sa.select(skill_version.c.snapshot).select_from(skill.join(skill_version,
        skill.c.published_version_id == skill_version.c.id)).where(common_filter(skill), skill.c.id == skill_id,
        skill.c.status == 1, visible_to(actor), common_filter(skill_version),
        skill_version.c.skill_id == skill_id))).scalar_one_or_none()
    if not row:
        raise AppError(403, "skill_unavailable", "Skill未发布、已停用或无使用权限")
    return row


@router.post("/{skill_id}/delete",summary="逻辑删除Skill，保留历史版本与运行快照")
async def delete_skill(skill_id:PathId,body:SkillVersionInput,actor:Employee,db:Database,request:Request):
    require_capability(actor,"skill:delete")
    await require_skill(db,skill_id,version=body.version)
    await db.execute(skill.update().where(skill.c.id==skill_id).values(status=2,is_deleted=1,**modification(actor)))
    await record_audit(db,request,actor,skill_id,"skill:delete",{"logical_delete":True})
    await db.commit();return {"status":"deleted"}
