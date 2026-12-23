"""模型使用申请与单级审批输入，金额通过十进制字符串提交"""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator


def decimal_text(value):
    if not isinstance(value, str):
        raise ValueError("金额必须为十进制字符串")
    return value


Money = Annotated[Decimal, BeforeValidator(decimal_text), Field(gt=0, max_digits=24, decimal_places=6)]
BudgetMoney = Annotated[Decimal, BeforeValidator(decimal_text), Field(gt=0, max_digits=20, decimal_places=2)]
PositiveId = Annotated[int, Field(gt=0, le=2**63 - 1)]
Currency = Literal["CNY", "USD"]


class AccessInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, str_strip_whitespace=True)


class PublishingPrice(AccessInput):
    currency: Currency
    input_per_million: Money
    output_per_million: Money
    max_output_tokens: int = Field(ge=1, le=8192)
    source: str = Field(default="", max_length=1000)


class PublishingFallback(AccessInput):
    resource_id: PositiveId
    price: PublishingPrice


class PublishInput(AccessInput):
    code: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    name: str = Field(min_length=1, max_length=100)
    resource_id: PositiveId
    data_policy: str = Field(default="", max_length=2000)
    version: int = Field(ge=0)

    system_prompt: str = Field(default="", max_length=4000)
    price: PublishingPrice | None = None
    fallback: PublishingFallback | None = None

    @model_validator(mode="after")
    def fallback_requires_policy(self):
        if self.fallback and (self.fallback.resource_id == self.resource_id or not self.data_policy or not self.price):
            raise ValueError("备用须与主部署不同，并明确数据发送范围及主备费率")
        return self


class BudgetInput(AccessInput):
    monthly_limit: BudgetMoney
    status: Literal[0, 1]
    version: int = Field(ge=0)
    reason: str = Field(default="", max_length=2000)


class ApplicationInput(AccessInput):
    product_id: PositiveId
    route_id: PositiveId
    requested_monthly_budget: BudgetMoney
    currency: Currency
    valid_until: AwareDatetime
    reason: str = Field(default="", max_length=2000)
    estimated_usage: str = Field(default="", max_length=1000)
    request_key: UUID

    @field_validator("valid_until")
    @classmethod
    def normalize_date(cls, value: datetime) -> datetime:
        return value.astimezone(UTC).replace(microsecond=0)


class DecisionInput(AccessInput):
    decision: Literal["approve", "reject"]
    approved_monthly_budget: BudgetMoney | None = None
    valid_until: AwareDatetime | None = None
    reason: str = Field(default="", max_length=2000)
    request_key: UUID
    version: int = Field(ge=0)

    @field_validator("valid_until")
    @classmethod
    def normalize_date(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(UTC).replace(microsecond=0) if value else None

    @model_validator(mode="after")
    def require_approval_terms(self):
        if self.decision == "approve" and (self.approved_monthly_budget is None or self.valid_until is None):
            raise ValueError("通过必须填写获批金额与期限")
        if self.decision == "reject" and (self.approved_monthly_budget is not None or self.valid_until is not None):
            raise ValueError("驳回不允许附带授权金额或期限")
        return self


class VersionInput(AccessInput):
    version: int = Field(ge=0)


class RevokeInput(VersionInput):
    reason: str = Field(default="", max_length=2000)


class ProductStatusInput(VersionInput):
    status: Literal[0, 1]
