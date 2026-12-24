"""管理员维护技能，员工按角色选择已发布版本，技能不授予业务或模型权限"""

from typing import Annotated

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from blm_ai_platform.platform_gateway.access import (
    Administrator, Database, Employee, Page, PathId, author, common_filter, iso_date, modification,
)
from blm_ai_platform.platform_gateway.invocation import identifier
from blm_ai_platform.platform_gateway.skill_models import skill, skill_audit, skill_role, skill_version
from blm_ai_platform.shared.browser_auth import protect_browser_request, session_cookie_name
from blm_ai_platform.shared.context import get_request_context
from blm_ai_platform.shared.errors import AppError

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


class SkillRolesInput(SkillVersionInput):
    role_ids: list[Annotated[str, Field(pattern=r"^[1-9][0-9]{0,18}$")]] = Field(max_length=100)

    @model_validator(mode="after")
    def unique_roles(self):
        if len(set(self.role_ids)) != len(self.role_ids):
            raise ValueError("角色不能重复")
        if any(int(value) >= 2**63 for value in self.role_ids):
            raise ValueError("角色ID超出范围")
        return self


def cookie(request):
    return SecretStr(request.cookies.get(session_cookie_name(request.app.state.settings.environment), ""))


def visible_to(actor):
    return sa.true() if actor.admin else sa.exists(sa.select(skill_role.c.id).where(
        common_filter(skill_role), skill_role.c.skill_id == skill.c.id, skill_role.c.role_id.in_(actor.role_ids)))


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


async def tool_options(request):
    result = await request.app.state.internal_client.business_mcp(cookie(request), "tools/list", {})
    tools = result.get("tools") if isinstance(result, dict) else None
    if not isinstance(tools, list) or len(tools) > 64 or any(not isinstance(item, dict)
        or not isinstance(item.get("name"), str) or not isinstance(item.get("annotations"), dict)
        or item["annotations"].get("readOnlyHint") is not True for item in tools):
        raise AppError(502, "business_tool_response_invalid", "业务工具目录格式异常")
    return [dict(name=item["name"], title=item.get("title", item["name"])) for item in tools]


async def check_tools(request, names):
    # 空范围继承运行时目录，保存及发布不依赖MCP在线
    if not names:
        return
    available = {item["name"] for item in await tool_options(request)}
    if set(names) - available:
        raise AppError(409, "skill_tools_unavailable", "所选工具已不可用，请重新选择")


@router.get("/options", summary="管理员读取可选只读工具和启用角色")
async def options(actor: Administrator, request: Request, include_tools: bool = True):
    roles = await request.app.state.internal_client.get_skill_roles(cookie(request))
    return dict(tools=await tool_options(request) if include_tools else [], roles=roles)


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
        .order_by(skill.c.id.desc()).offset((page - 1) * 20).limit(20))).scalars().all()
    return dict(items=rows, total=total, page=page, page_size=20)


@router.get("", summary="管理员分页查看Skill草稿及发布状态")
async def management(actor: Administrator, db: Database, page: Page = 1,
    query: Annotated[str, Query(max_length=100)] = ""):
    conditions = [common_filter(skill)]
    if query.strip():
        conditions.append(skill.c.name.startswith(query.strip(), autoescape=True))
    total = await db.scalar(sa.select(sa.func.count()).select_from(skill).where(*conditions))
    rows = (await db.execute(sa.select(skill).where(*conditions).order_by(skill.c.id.desc())
        .offset((page - 1) * 20).limit(20))).mappings().all()
    return dict(items=[dict(id=str(row["id"]), code=row["code"], name=row["name"], description=row["description"],
        status=row["status"], version=row["lock_version"], published_version=row["version_number"],
        updated_at=iso_date(row["modify_date"])) for row in rows], total=total, page=page, page_size=20)


@router.get("/available/{skill_id}", summary="员工查看有权使用的Skill发布内容")
async def available_detail(skill_id: PathId, actor: Employee, db: Database):
    return await execution_skill(db, actor, skill_id)


@router.post("", summary="管理员创建Skill草稿", status_code=201)
async def create(body: SkillInput, actor: Administrator, db: Database, request: Request):
    await check_tools(request, body.tools)
    skill_id = identifier()
    await db.execute(skill.insert().values(id=skill_id, **body.model_dump(), **author(actor)))
    await record_audit(db, request, actor, skill_id, "skill:create", dict(
        changes={key: dict(before=None, after=value) for key, value in body.model_dump().items()}))
    await db.commit()
    return dict(id=str(skill_id))


@router.get("/{skill_id}", summary="管理员查看草稿和角色授权")
async def detail(skill_id: PathId, actor: Administrator, db: Database):
    row = await require_skill(db, skill_id)
    roles = (await db.scalars(sa.select(skill_role.c.role_id).where(common_filter(skill_role),
        skill_role.c.skill_id == skill_id).order_by(skill_role.c.role_id))).all()
    return dict(id=str(row["id"]), **{key: row[key] for key in SkillInput.model_fields},
        status=row["status"], version=row["lock_version"], published_version=row["version_number"], role_ids=[str(value) for value in roles])


@router.put("/{skill_id}", summary="管理员修改草稿，不改变已发布内容")
async def edit(skill_id: PathId, body: SkillEditInput, actor: Administrator, db: Database, request: Request):
    await check_tools(request, body.tools)
    row = await require_skill(db, skill_id, version=body.version)
    if body.code != row["code"]:
        raise AppError(422, "skill_code_immutable", "Skill编码创建后不可修改")
    await db.execute(skill.update().where(skill.c.id == skill_id).values(
        **body.model_dump(exclude={"version"}), **modification(actor)))
    await record_audit(db, request, actor, skill_id, "skill:edit", dict(draft_version=body.version + 1,
        changes={key: dict(before=row[key], after=value) for key, value in body.model_dump(exclude={"version"}).items()
            if row[key] != value}))
    await db.commit()
    return dict(version=body.version + 1)


@router.post("/{skill_id}/publish", summary="管理员发布不可变版本并启用Skill")
async def publish(skill_id: PathId, body: SkillVersionInput, actor: Administrator, db: Database, request: Request):
    row = await require_skill(db, skill_id, version=body.version)
    await check_tools(request, row["tools"] or [])
    # 种子草稿和在线编辑遵循相同的内容约束
    content = SkillInput.model_validate({key: row[key] for key in SkillInput.model_fields})
    version_id, number = identifier(), row["version_number"] + 1
    snapshot = dict(id=str(skill_id), version_id=str(version_id), version=number, **content.model_dump())
    await db.execute(skill_version.insert().values(id=version_id, skill_id=skill_id, version=number,
        snapshot=snapshot, **author(actor)))
    await db.execute(skill.update().where(skill.c.id == skill_id).values(status=1, published_version_id=version_id,
        version_number=number, **modification(actor)))
    await record_audit(db, request, actor, skill_id, "skill:publish", dict(version=number, version_id=str(version_id),
        changes=dict(status=dict(before=row["status"], after=1),
            published_version=dict(before=row["version_number"], after=number))))
    await db.commit()
    return dict(version=body.version + 1, published_version=number)


@router.post("/{skill_id}/disable", summary="停用Skill，禁止新运行，保留历史版本和既有运行")
async def disable(skill_id: PathId, body: SkillVersionInput, actor: Administrator, db: Database, request: Request):
    row = await require_skill(db, skill_id, version=body.version)
    await db.execute(skill.update().where(skill.c.id == skill_id).values(status=2, **modification(actor)))
    await record_audit(db, request, actor, skill_id, "skill:disable", dict(
        changes=dict(status=dict(before=row["status"], after=2))))
    await db.commit()
    return dict(version=body.version + 1)


@router.put("/{skill_id}/roles", summary="替换Skill使用角色，空列表仅管理员可使用")
async def roles(skill_id: PathId, body: SkillRolesInput, actor: Administrator, db: Database, request: Request):
    choices = await request.app.state.internal_client.get_skill_roles(cookie(request))
    if set(body.role_ids) - {item["id"] for item in choices}:
        raise AppError(422, "skill_role_invalid", "角色不存在或已停用")
    await require_skill(db, skill_id, version=body.version)
    previous_roles = sorted(str(value) for value in (await db.scalars(sa.select(skill_role.c.role_id).where(
        common_filter(skill_role), skill_role.c.skill_id == skill_id))).all())
    await db.execute(skill_role.update().where(common_filter(skill_role), skill_role.c.skill_id == skill_id)
        .values(is_deleted=1, **modification(actor)))
    for value in body.role_ids:
        role_id = int(value)
        existing = await db.scalar(sa.select(skill_role.c.id).where(skill_role.c.tenant_id == 0,
            skill_role.c.skill_id == skill_id, skill_role.c.role_id == role_id))
        if existing:
            await db.execute(skill_role.update().where(skill_role.c.id == existing).values(is_deleted=0, **modification(actor)))
        else:
            await db.execute(skill_role.insert().values(id=identifier(), skill_id=skill_id, role_id=role_id, **author(actor)))
    await db.execute(skill.update().where(skill.c.id == skill_id).values(**modification(actor)))
    await record_audit(db, request, actor, skill_id, "skill:roles", dict(role_ids=body.role_ids,
        changes=dict(role_ids=dict(before=previous_roles, after=sorted(body.role_ids)))
            if previous_roles != sorted(body.role_ids) else {}))
    await db.commit()
    return dict(version=body.version + 1)


@router.get("/{skill_id}/versions", summary="管理员分页查看不可变发布内容")
async def versions(skill_id: PathId, actor: Administrator, db: Database, page: Page = 1):
    await require_skill(db, skill_id)
    conditions = [common_filter(skill_version), skill_version.c.skill_id == skill_id]
    total = await db.scalar(sa.select(sa.func.count()).select_from(skill_version).where(*conditions))
    rows = (await db.execute(sa.select(skill_version).where(*conditions).order_by(skill_version.c.version.desc())
        .offset((page - 1) * 20).limit(20))).mappings().all()
    return dict(items=[dict(**row["snapshot"], created_at=iso_date(row["create_date"])) for row in rows],
        total=total, page=page, page_size=20)


@router.get("/{skill_id}/audits", summary="管理员分页查看Skill修改日志")
async def audits(skill_id: PathId, actor: Administrator, db: Database, page: Page = 1):
    await require_skill(db, skill_id)
    conditions = [common_filter(skill_audit), skill_audit.c.skill_id == skill_id]
    total = await db.scalar(sa.select(sa.func.count()).select_from(skill_audit).where(*conditions))
    rows = (await db.execute(sa.select(skill_audit).where(*conditions).order_by(skill_audit.c.create_date.desc(),
        skill_audit.c.id.desc()).offset((page - 1) * 20).limit(20))).mappings().all()
    return dict(items=[dict(id=str(row["id"]), action=row["action"], actor=row["create_user_name"],
        created_at=iso_date(row["create_date"]), request_id=row["request_id"], details=row["details"]) for row in rows],
        total=total, page=page, page_size=20)


async def execution_skill(db, actor, skill_id):
    """提交运行时固定已发布内容，草稿编辑和后续发布不改变本次任务"""
    await require_skill(db, skill_id)
    row = (await db.execute(sa.select(skill_version.c.snapshot).select_from(skill.join(skill_version,
        skill.c.published_version_id == skill_version.c.id)).where(common_filter(skill), skill.c.id == skill_id,
        skill.c.status == 1, visible_to(actor), common_filter(skill_version),
        skill_version.c.skill_id == skill_id))).scalar_one_or_none()
    if not row:
        raise AppError(403, "skill_unavailable", "Skill未发布、已停用或无使用权限")
    return row
