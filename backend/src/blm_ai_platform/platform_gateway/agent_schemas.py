"""首版只接收服务端注册的只读模板，不接受代码、任意节点或执行身份。"""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ObjectId = Annotated[str, Field(pattern=r"^[1-9][0-9]{0,18}$")]
ToolName = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$")]


class AgentSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class AgentLimits(AgentSchema):
    max_model_calls: int = Field(default=8, ge=1, le=8)
    max_tool_calls: int = Field(default=20, ge=0, le=20)
    parallel_reads: int = Field(default=2, ge=1, le=2)
    parallel_writes: Literal[1] = 1
    max_tokens: int | None = Field(default=None, ge=1, le=1000000)
    max_cost: str | None = Field(default=None, pattern=r"^(0|[1-9][0-9]{0,17})(\.[0-9]{1,6})?$")
    currency: Literal[1, 2] = 1
    run_timeout_seconds: int | None = Field(default=None, ge=1, le=86400)
    node_timeout_seconds: int | None = Field(default=None, ge=1, le=3600)
    approval_ttl_seconds: int | None = Field(default=None, ge=1, le=86400)

    @model_validator(mode="after")
    def consistent(self):
        if self.max_cost is not None and Decimal(self.max_cost) <= 0:
            raise ValueError("金额上限必须大于零")
        if self.node_timeout_seconds and self.run_timeout_seconds and self.node_timeout_seconds > self.run_timeout_seconds:
            raise ValueError("节点时限不能超过任务总时限")
        return self


class AgentDraftLimits(AgentLimits):
    max_model_calls: int | None = Field(default=None, ge=1, le=8)
    max_tool_calls: int | None = Field(default=None, ge=0, le=20)
    parallel_reads: int | None = Field(default=None, ge=1, le=2)
    currency: Literal[1, 2] | None = None


class AgentDraft(AgentSchema):
    template: Literal["readonly-tools-v1"] = "readonly-tools-v1"
    instructions: str = Field(default="", max_length=8000)
    model_product_id: str = Field(default="0", pattern=r"^(0|[1-9][0-9]{0,18})$")
    skill_version_ids: list[ObjectId] = Field(default_factory=list, max_length=20)
    tools: list[ToolName] = Field(default_factory=list, max_length=20)
    limits: AgentDraftLimits = Field(default_factory=AgentDraftLimits)

    @field_validator("limits", mode="before")
    @classmethod
    def accept_explicit_limits(cls, value):
        if isinstance(value, AgentLimits) and not isinstance(value, AgentDraftLimits):
            return value.model_dump()
        return value

    @model_validator(mode="after")
    def unique_references(self):
        if len(set(self.tools)) != len(self.tools) or len(set(self.skill_version_ids)) != len(self.skill_version_ids):
            raise ValueError("Skill版本和工具不能重复")
        if any(int(value) >= 2**63 for value in [self.model_product_id, *self.skill_version_ids]):
            raise ValueError("引用ID超出范围")
        return self


class AgentCreate(AgentSchema):
    code: str = Field(pattern=r"^[a-z][a-z0-9-]{0,99}$")
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=2000)
    draft: AgentDraft = Field(default_factory=AgentDraft)

    @model_validator(mode="after")
    def name_required(self):
        if not self.name.strip():
            raise ValueError("Agent名称不能为空")
        return self


class AgentEdit(AgentSchema):
    lock_version: int = Field(ge=0)
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=2000)
    draft: AgentDraft

    @model_validator(mode="after")
    def name_required(self):
        if not self.name.strip():
            raise ValueError("Agent名称不能为空")
        return self


class AgentDelete(AgentSchema):
    lock_version: int = Field(ge=0)


class AgentCandidate(AgentSchema):
    draft_lock_version: int = Field(ge=0)
