"""数据库托管的厂商与模型配置，所有入口仅供管理员接入管理"""

import secrets
from typing import Annotated, Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from blm_ai_platform.platform_gateway.admin import require_model_admin
from blm_ai_platform.platform_gateway.credentials import decrypt_credential, encrypt_credential
from blm_ai_platform.platform_gateway.model_client import ProviderConnection, validate_provider_url
from blm_ai_platform.platform_gateway.models import model_config_audit, model_credential, model_provider, model_resource
from blm_ai_platform.platform_gateway.schemas import ChatResult, ProviderModel
from blm_ai_platform.shared.browser_auth import BrowserPrincipal, protect_browser_request
from blm_ai_platform.shared.context import get_request_context
from blm_ai_platform.shared.db.dependencies import get_db_session
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.authorization import require_capability


ProviderName = Literal["deepseek", "qwen"]
Database = Annotated[AsyncSession, Depends(get_db_session)]
ModelAdmin = Annotated[BrowserPrincipal, Depends(require_model_admin)]
router = APIRouter(prefix="/api/v1/admin", tags=["model-admin"], dependencies=[Depends(protect_browser_request)])


class ResourceModel(ProviderModel):
    status: int
    version: int
    catalog_source: int


class ProviderOverview(BaseModel):
    provider: ProviderName
    name: str
    base_url: str
    configured: bool
    enabled: bool
    timeout_seconds: int
    version: int
    status: Literal["not_configured", "connected", "unverified", "auth_failed", "unavailable", "disabled"]
    access_mode: Literal["administrator_only"] = "administrator_only"
    models: list[ResourceModel]


class ChatInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    model: str = Field(min_length=1, max_length=128)
    prompt: str = Field(min_length=1, max_length=4000)
    max_tokens: int = Field(default=256, ge=1)

    @field_validator("prompt")
    @classmethod
    def validate_prompt(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("调试文本不能为空白")
        return value


class ProviderInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    name: str = Field(min_length=1, max_length=100)
    base_url: str = Field(min_length=1, max_length=300)
    status: Literal[0, 1]
    timeout_seconds: int = Field(ge=5, le=120)
    version: int = Field(ge=0)
    api_key: SecretStr | None = Field(default=None, min_length=1, max_length=4096, repr=False)

    @field_validator("api_key")
    @classmethod
    def validate_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and any(ord(char) < 33 or ord(char) > 126 for char in value.get_secret_value()):
            raise ValueError("API Key不能包含空白或非ASCII字符")
        return value

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("名称不能为空白")
        return value.strip()


class ResourceInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    status: Literal[0, 1]
    debug_max_tokens: int = Field(ge=1)
    version: int = Field(ge=0)
    context_window: int | None = Field(default=None, ge=1, le=2097152)


class ResourceCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, str_strip_whitespace=True)
    model_code: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")
    name: str = Field(min_length=1, max_length=300)
    status: Literal[0, 1] = 0
    debug_max_tokens: int = Field(ge=1, le=2147483647)
    context_window: int | None = Field(default=None, ge=1, le=2097152)


async def load_provider(session: AsyncSession, provider: str, *, locked: bool = False):
    statement = sa.select(model_provider).where(
        model_provider.c.code == provider, model_provider.c.tenant_id == 0, model_provider.c.is_deleted == 0,
    )
    row = (await session.execute(statement.with_for_update() if locked else statement)).mappings().one_or_none()
    if row is None:
        raise AppError(404, "model_provider_missing", "模型厂商尚未初始化")
    return row


async def overview(session: AsyncSession, provider: ProviderName) -> ProviderOverview:
    row = await load_provider(session, provider)
    configured = bool(await session.scalar(sa.select(sa.exists().where(
        model_credential.c.provider_id == row["id"], model_credential.c.tenant_id == 0,
        model_credential.c.is_deleted == 0, model_credential.c.status == 1,
        model_credential.c.ciphertext.is_not(None), model_credential.c.ciphertext != "",
    ))))
    resources = (await session.execute(sa.select(model_resource).where(
        model_resource.c.provider_id == row["id"], model_resource.c.tenant_id == 0,
        model_resource.c.is_deleted == 0,
    ).order_by(model_resource.c.model_code))).mappings().all()
    status = {0: "unverified", 1: "connected", 2: "auth_failed", 3: "unavailable"}.get(row["credential_status"], "unverified")
    if not configured:
        status = "not_configured"
    if row["status"] != 1:
        status = "disabled"
    return ProviderOverview(
        provider=provider, name=row["name"], base_url=row["base_url"], configured=configured,
        enabled=row["status"] == 1, timeout_seconds=row["timeout_seconds"], version=row["lock_version"], status=status,
        models=[ResourceModel(
            id=item["model_code"], owned_by=provider, name=item["name"], status=item["status"],
            version=item["lock_version"], catalog_source=item["catalog_source"],
            context_window=item["context_window"] or None, max_output_tokens=item["debug_max_tokens"],
        ) for item in resources],
    )


async def audit_config(session: AsyncSession, request: Request, actor: BrowserPrincipal,
                       provider_id: int, action: str, details: dict, resource_id: int = 0) -> None:
    await session.execute(model_config_audit.insert().values(
        id=secrets.randbelow(2**63 - 1) + 1, provider_id=provider_id, resource_id=resource_id,
        action=action, details=details, request_id=get_request_context(request).request_id,
        create_user_id=int(actor.id), create_user_name=actor.username,
        modify_user_id=int(actor.id), modify_user_name=actor.username,
    ))


@router.get("/{provider}", summary="读取数据库中的厂商及模型配置，不发送厂商请求")
async def provider_overview(provider: ProviderName, actor: ModelAdmin, session: Database) -> ProviderOverview:
    return await overview(session, provider)


@router.put("/{provider}/config", summary="保存厂商配置及可选的新API Key，留空保持原凭据")
async def update_provider(
    provider: ProviderName, body: ProviderInput, actor: ModelAdmin, session: Database, request: Request,
) -> ProviderOverview:
    try:
        base_url = validate_provider_url(provider, body.base_url)
    except ValueError:
        raise AppError(422, "invalid_model_endpoint", "只允许所选厂商的官方HTTPS基础地址") from None
    row = await load_provider(session, provider, locked=True)
    if row["lock_version"] != body.version:
        raise AppError(409, "model_config_changed", "厂商配置已变更，请刷新后再保存")
    changes = dict(name=body.name, base_url=base_url, status=body.status, timeout_seconds=body.timeout_seconds,
                   lock_version=model_provider.c.lock_version + 1, modify_user_id=int(actor.id),
                   modify_user_name=actor.username, modify_date=sa.func.utc_timestamp())
    if body.api_key is not None or row["base_url"] != base_url:
        changes.update(credential_status=0, checked_at=sa.text("'1970-01-01 00:00:00'"))
    if body.api_key is not None:
        require_capability(actor,"credential:update")
        ciphertext = encrypt_credential(request.app.state.settings.model_credentials_master_key, body.api_key)
        credential_id = await session.scalar(sa.select(model_credential.c.id).where(
            model_credential.c.provider_id == row["id"], model_credential.c.tenant_id == 0,
            model_credential.c.is_deleted == 0,
        ))
        values = dict(ciphertext=ciphertext, status=1, encryption_version=1, modify_user_id=int(actor.id),
                      modify_user_name=actor.username, modify_date=sa.func.utc_timestamp())
        if credential_id is None:
            await session.execute(model_credential.insert().values(
                id=secrets.randbelow(2**63 - 1) + 1, provider_id=row["id"],
                create_user_id=int(actor.id), create_user_name=actor.username, **values,
            ))
        else:
            await session.execute(model_credential.update().where(model_credential.c.id == credential_id).values(
                lock_version=model_credential.c.lock_version + 1, **values,
            ))
    await session.execute(model_provider.update().where(model_provider.c.id == row["id"]).values(**changes))
    await audit_config(session, request, actor, row["id"], "provider:update", {
        "old_status": row["status"], "status": body.status, "credential_rotated": body.api_key is not None,
        "base_url_changed": row["base_url"] != base_url, "timeout_seconds": body.timeout_seconds,
    })
    await session.commit()
    return await overview(session, provider)


@router.put("/{provider}/models/{model_code}", summary="持久化当前厂商模型的调试启停及输出限制")
async def update_resource(
    provider: ProviderName, model_code: str, body: ResourceInput, actor: ModelAdmin,
    session: Database, request: Request,
) -> ProviderOverview:
    row = await load_provider(session, provider, locked=True)
    resource = (await session.execute(sa.select(model_resource).where(
        model_resource.c.provider_id == row["id"], model_resource.c.model_code == model_code,
        model_resource.c.tenant_id == 0, model_resource.c.is_deleted == 0,
    ).with_for_update())).mappings().one_or_none()
    if resource is None:
        raise AppError(404, "model_resource_missing", "模型资源不存在")
    if resource["lock_version"] != body.version:
        raise AppError(409, "model_resource_changed", "模型配置已变更，请刷新后再保存")
    await session.execute(model_resource.update().where(model_resource.c.id == resource["id"]).values(
        status=body.status, debug_max_tokens=body.debug_max_tokens,
        **({"context_window": body.context_window} if body.context_window is not None else {}),
        lock_version=model_resource.c.lock_version + 1, modify_date=sa.func.utc_timestamp(),
        modify_user_id=int(actor.id), modify_user_name=actor.username,
    ))
    await session.execute(model_provider.update().where(model_provider.c.id == row["id"]).values(
        lock_version=model_provider.c.lock_version + 1,
    ))
    await audit_config(session, request, actor, row["id"], "resource:update", {
        "old_status": resource["status"], "status": body.status,
        "old_debug_max_tokens": resource["debug_max_tokens"], "debug_max_tokens": body.debug_max_tokens,
        "context_window": body.context_window if body.context_window is not None else resource["context_window"],
    }, resource["id"])
    await session.commit()
    return await overview(session, provider)


@router.post("/{provider}/models", status_code=201, summary="新增厂商模型资源")
async def create_resource(
    provider: ProviderName, body: ResourceCreateInput, actor: ModelAdmin, session: Database, request: Request,
) -> ProviderOverview:
    row = await load_provider(session, provider, locked=True)
    exists = await session.scalar(sa.select(model_resource.c.id).where(
        model_resource.c.tenant_id == 0, model_resource.c.provider_id == row["id"],
        model_resource.c.model_code == body.model_code,
    ))
    if exists is not None:
        raise AppError(409, "model_resource_exists", "该厂商已存在此模型标识")
    resource_id = secrets.randbelow(2**63 - 1) + 1
    await session.execute(model_resource.insert().values(
        id=resource_id, provider_id=row["id"], model_code=body.model_code, name=body.name,
        status=body.status, debug_max_tokens=body.debug_max_tokens, context_window=body.context_window or 0,
        create_user_id=int(actor.id), create_user_name=actor.username,
        modify_user_id=int(actor.id), modify_user_name=actor.username,
    ))
    await session.execute(model_provider.update().where(model_provider.c.id == row["id"]).values(
        lock_version=model_provider.c.lock_version + 1,
    ))
    await audit_config(session, request, actor, row["id"], "resource:create", {
        "model_code": body.model_code, "status": body.status,
    }, resource_id)
    await session.commit()
    return await overview(session, provider)


@router.post("/{provider}/chat", summary="从数据库读取当前配置后执行单轮调试，将消耗厂商额度")
async def debug_chat(
    provider: ProviderName, body: ChatInput, actor: ModelAdmin, session: Database, request: Request,
) -> ChatResult:
    raise AppError(410,"unmetered_debug_retired","厂商直连调试已关闭，请使用已发布逻辑模型的Chat或个人Key，统一校验权限与预算")


async def record_check(session: AsyncSession, config: ProviderConnection, status: int) -> None:
    """旧凭据的响应不覆盖并发修改后的新配置状态"""
    await session.execute(model_provider.update().where(
        model_provider.c.id == config.provider_id, model_provider.c.tenant_id == 0,
        model_provider.c.lock_version == config.version,
    ).values(credential_status=status, checked_at=sa.func.utc_timestamp()))
    await session.commit()
