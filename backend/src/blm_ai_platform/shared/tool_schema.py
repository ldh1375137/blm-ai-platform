"""MCP 工具契约与参数校验"""

import json
import math

from blm_ai_platform.shared.errors import AppError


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
