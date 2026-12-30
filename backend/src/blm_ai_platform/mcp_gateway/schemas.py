"""只读MCP登记、发布与调用契约；首期显式限制JSON Schema子集"""

import json
import math
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from blm_ai_platform.shared.errors import AppError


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


def encoded(value):
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (ValueError, UnicodeError, RecursionError):
        raise AppError(422, "mcp_data_invalid", "工具数据包含无效数值、编码或嵌套结构") from None


def schema_check(schema, depth=0):
    """拒绝未实现的关键字，不把复杂Schema静默当作已校验"""
    keys = {"type", "properties", "required", "additionalProperties", "items", "enum", "description", "title",
            "default", "minimum", "maximum", "minLength", "maxLength", "minItems", "maxItems", "$schema"}
    if depth > 8 or not isinstance(schema, dict) or set(schema) - keys:
        raise AppError(422, "mcp_schema_unsupported", "Schema包含未支持的结构或关键字")
    kind = schema.get("type")
    if not isinstance(kind, str) or kind not in {"object", "array", "string", "integer", "number", "boolean", "null"}:
        raise AppError(422, "mcp_schema_unsupported", "Schema须显式声明单一类型")
    constraints = {"object": {"properties", "required", "additionalProperties"}, "array": {"items", "minItems", "maxItems"},
                   "string": {"minLength", "maxLength"}, "integer": {"minimum", "maximum"}, "number": {"minimum", "maximum"},
                   "boolean": set(), "null": set()}
    annotations = {"type", "enum", "description", "title", "default", "$schema"}
    if set(schema) - annotations - constraints[kind]:
        raise AppError(422, "mcp_schema_unsupported", "Schema关键字与声明类型不匹配")
    if "$schema" in schema and schema["$schema"] != "https://json-schema.org/draft/2020-12/schema":
        raise AppError(422, "mcp_schema_unsupported", "仅支持JSON Schema 2020-12子集")
    for key in ("minimum", "maximum", "minLength", "maxLength", "minItems", "maxItems"):
        if key in schema and (type(schema[key]) not in (int, float) or (type(schema[key]) is float and not math.isfinite(schema[key])) or
                              (key not in {"minimum", "maximum"} and (type(schema[key]) is not int or schema[key] < 0))):
            raise AppError(422, "mcp_schema_unsupported", "Schema边界必须为有效数值")
    if "enum" in schema and (not isinstance(schema["enum"], list) or not schema["enum"]):
        raise AppError(422, "mcp_schema_unsupported", "Schema枚举必须为非空数组")
    if kind == "object":
        properties, required = schema.get("properties", {}), schema.get("required", [])
        if (schema.get("additionalProperties") is not False or not isinstance(properties, dict) or
                len(properties) > 100 or not isinstance(required, list) or
                any(not isinstance(key, str) or key not in properties for key in required)):
            raise AppError(422, "mcp_schema_unsupported", "对象须关闭额外属性，required须引用已声明属性")
        for value in properties.values():
            schema_check(value, depth + 1)
    if kind == "array":
        schema_check(schema.get("items"), depth + 1)


def validate_value(value, schema):
    kind = schema["type"]
    valid = {"object": type(value) is dict, "array": type(value) is list, "string": type(value) is str,
             "integer": type(value) is int, "number": type(value) in (int, float),
             "boolean": type(value) is bool, "null": value is None}[kind]
    if not valid or (kind == "number" and type(value) is float and not math.isfinite(value)):
        raise AppError(422, "mcp_schema_mismatch", "工具数据类型不符合发布Schema")
    if "enum" in schema and encoded(value) not in [encoded(item) for item in schema["enum"]]:
        raise AppError(422, "mcp_schema_mismatch", "工具数据不在发布枚举范围内")
    if kind == "object":
        properties = schema.get("properties", {})
        if set(value) - set(properties) or any(key not in value for key in schema.get("required", [])):
            raise AppError(422, "mcp_schema_mismatch", "工具参数缺失或包含未声明字段")
        for key, item in value.items():
            validate_value(item, properties[key])
    if kind == "array":
        for item in value:
            validate_value(item, schema["items"])
    if kind in {"array", "string"}:
        low, high = ("minItems", "maxItems") if kind == "array" else ("minLength", "maxLength")
        if len(value) < schema.get(low, 0) or len(value) > schema.get(high, 65536):
            raise AppError(422, "mcp_schema_mismatch", "工具数据长度超出发布范围")
    if kind in {"integer", "number"} and (value < schema.get("minimum", -math.inf) or value > schema.get("maximum", math.inf)):
        raise AppError(422, "mcp_schema_mismatch", "工具数据数值超出发布范围")
