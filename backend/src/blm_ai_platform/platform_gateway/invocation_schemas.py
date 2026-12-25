"""个人凭据、预算配置与严格文本子集的入参，不接受路由及身份覆盖"""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from blm_ai_platform.platform_gateway.access_schemas import Money, BudgetMoney, Currency, VersionInput


class KeyInput(VersionInput):
    app_id: int = Field(default=0,ge=0,le=2**63-1)
    access_group_id: int = Field(default=0,ge=0,le=2**63-1)
    allowed_models: list[Annotated[str,Field(pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")]] = Field(default_factory=list,max_length=100)
    monthly_limit: BudgetMoney | None = None
    rpm: int = Field(default=30,ge=1,le=30)
    tpm: int = Field(default=200000,ge=1,le=200000)
    action: Literal["issue", "rotate"]
    request_key: UUID
    valid_until: datetime

    @field_validator("valid_until")
    @classmethod
    def timezone_required(cls, value):
        if value.tzinfo is None:
            raise ValueError("必须提供时区")
        return value


class SubjectBudgetInput(VersionInput):
    scope: Literal[2, 3, 5]
    subject_id: int = Field(gt=0, le=2**63 - 1)
    currency: Currency
    monthly_limit: BudgetMoney
    status: Literal[0, 1]
    reason: str = Field(default="", max_length=2000)


class PriceInput(VersionInput):
    currency: Currency
    input_per_million: Money
    output_per_million: Money
    reserve_per_call: Decimal = Field(default=Decimal("0"), ge=0, max_digits=24, decimal_places=6)
    max_output_tokens: int = Field(ge=1)
    status: Literal[0, 1]
    source: str = Field(default="", max_length=1000)


class TextMessage(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1, max_length=16000)


class StreamOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    include_usage: bool = False


class CompletionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    model: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9-]*$")
    messages: list[TextMessage] = Field(min_length=1, max_length=32)
    max_tokens: int = Field(ge=1)
    stream: bool = False
    n: Literal[1] = 1
    stream_options: StreamOptions | None = None

    @field_validator("stream", "n", mode="before")
    @classmethod
    def literal_types(cls, value, info):
        if info.field_name == "stream" and type(value) is not bool:
            raise ValueError("stream必须为布尔值")
        if info.field_name == "n" and type(value) is not int:
            raise ValueError("n必须为整数1")
        return value

    @field_validator("messages")
    @classmethod
    def limit_text(cls, value):
        if sum(len(item.content.encode("utf-8")) for item in value) > 32000:
            raise ValueError("文本输入不得超过32000字节")
        return value

    @model_validator(mode="after")
    def streaming_options(self):
        if self.stream_options is not None and not self.stream:
            raise ValueError("stream_options仅用于流式调用")
        return self


class ReconcileInput(VersionInput):
    cost_amount: Annotated[Decimal, Field(ge=0, max_digits=24, decimal_places=6, allow_inf_nan=False)]
    reason: str = Field(default="", max_length=2000)

    @field_validator("cost_amount", mode="before")
    @classmethod
    def reject_float(cls, value):
        if isinstance(value, (float, bool)):
            raise ValueError("金额必须用十进制字符串提交")
        return value
