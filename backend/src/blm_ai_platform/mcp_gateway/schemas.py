"""只读MCP登记、发布与调用契约；首期显式限制JSON Schema子集"""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ServerInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    name: str = Field(min_length=1, max_length=100)
    endpoint: str = Field(min_length=1, max_length=1000)
    owner: str = Field(min_length=1, max_length=100)
    environment: Literal[1, 2]
    credential_ref: str = Field(default="", max_length=100, pattern=r"^[A-Za-z0-9_-]*$")

    @field_validator("environment", mode="before")
    @classmethod
    def environment_type(cls, value):
        if type(value) is not int:
            raise ValueError("环境须为整数枚举")
        return value


class VersionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    version: int = Field(ge=0)


class ServerEditInput(VersionInput):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)
    owner: str = Field(min_length=1, max_length=100)


class ServerDeleteInput(VersionInput):
    tools_digest: str = Field(pattern=r"^[0-9a-f]{64}$")


class Acl(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    users: list[str] = Field(default_factory=list, max_length=100)
    roles: list[str] = Field(default_factory=list, max_length=100)
    departments: list[str] = Field(default_factory=list, max_length=100)


class PublishInput(VersionInput):
    acl: Acl
    readonly_public_confirmed: Literal[True]
    review_note: str = Field(min_length=5, max_length=1000)

    @field_validator("readonly_public_confirmed", mode="before")
    @classmethod
    def confirmed_type(cls, value):
        if value is not True:
            raise ValueError("须明确确认只读公共资源")
        return value


class CallInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    request_key: UUID
    arguments: dict = Field(default_factory=dict)
