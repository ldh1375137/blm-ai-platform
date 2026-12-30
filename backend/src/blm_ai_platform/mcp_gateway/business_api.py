"""从受控配置提供业务API工具，只向测试环境发送本人授权的服务端Token"""

import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx
import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from blm_ai_platform.mcp_gateway.schemas import encoded, schema_check, validate_value
from blm_ai_platform.mcp_gateway.models import builtin_catalog, builtin_tool_config
from blm_ai_platform.shared.db.schema import BUSINESS_TOOL_CONFIG_REVISIONS, MCP_BUILTIN_CATALOG_REVISION, MCP_SERVICE_PROFILE_REVISION
from blm_ai_platform.shared.errors import AppError


class ApiSite(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    origin: str
    system: Literal["AMS", "WMS", "OMS"]


class ApiTool(ApiSite):
    name: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
    description: str = Field(min_length=1, max_length=4000)
    inputSchema: dict
    path: str
    method: Literal["GET", "POST"]
    readonly_confirmed: Literal[True]
    parameters: dict
    query: dict = Field(default_factory=dict)
    row_fields: list[str] = Field(min_length=1, max_length=30)
    dictionaries: dict[str, str] = Field(default_factory=dict, max_length=8)
    pagination: bool = False
    title: str = Field(default="", max_length=100)
    business_system: Literal["AMS", "WMS", "OMS"] | None = None
    identity_site: ApiSite | None = None


def api_tools(settings):
    """迁移前版本读取旧文件，数据库配置启用后只读取数据库。"""
    path = Path(settings.business_api_tools_file) if settings.business_api_tools_file else (
        Path(__file__).resolve().parents[3] / "config" / "business-tools.test.json")
    try:
        raw = path.read_bytes()
        if len(raw) > 131072:
            raise ValueError()
        return validate_tools(settings, json.loads(raw))
    except (OSError, ValueError, RecursionError):
        raise AppError(503, "business_tool_config_invalid", "业务API工具配置无效，请管理员核对") from None


def validate_tools(settings, definitions):
    try:
        tools = TypeAdapter(list[ApiTool]).validate_python(definitions)
        if len(tools) > 64 or len({item.name for item in tools}) != len(tools):
            raise ValueError()
        for item in tools:
            schema_check(item.inputSchema)
            if item.inputSchema["type"] != "object":
                raise ValueError()
            if item.pagination and item.inputSchema.get("properties", {}).get("page", {}).get("type") != "integer":
                raise ValueError()
            api_url(settings, item.origin, item.path)
            if item.business_system is None:
                item.business_system = urlsplit(item.origin).hostname.split("-")[0].upper()
            if item.identity_site is not None:
                api_url(settings, item.identity_site.origin, "/wms/user/getInfo")
            for field, path in item.dictionaries.items():
                if field not in item.row_fields:
                    raise ValueError()
                api_url(settings, item.origin, path)
        return tools
    except (ValueError, RecursionError):
        raise AppError(503, "business_tool_config_invalid", "业务API工具配置无效，请管理员核对") from None


async def configured_api_tools(db, settings):
    revision = await db.scalar(sa.text("SELECT version_num FROM alembic_version"))
    if revision not in BUSINESS_TOOL_CONFIG_REVISIONS:
        return api_tools(settings)
    rows = (await db.execute(sa.select(builtin_tool_config).where(builtin_tool_config.c.enabled == 1)
        .order_by(builtin_tool_config.c.sort_order, builtin_tool_config.c.name).limit(65))).mappings().all()
    definitions = [{**row["definition"], "name": row["name"], "business_system": row["business_system"]}
        if isinstance(row["definition"], dict) else None for row in rows]
    return validate_tools(settings, definitions)


def builtin_catalog_query(revision):
    if revision == MCP_SERVICE_PROFILE_REVISION:
        return sa.select(builtin_catalog)
    c = builtin_catalog.c
    return sa.select(c.business_system, c.removed_tools, c.is_deleted, c.lock_version)


async def builtin_catalog_states(db):
    revision = await db.scalar(sa.text("SELECT version_num FROM alembic_version"))
    if revision not in {
        MCP_BUILTIN_CATALOG_REVISION, *BUSINESS_TOOL_CONFIG_REVISIONS,
    }:
        return {}
    rows = (await db.execute(builtin_catalog_query(revision))).mappings().all()
    return {row["business_system"]: row for row in rows}


def filter_builtin_tools(tools, states):
    return [tool for tool in tools if not states.get(tool.business_system, {}).get("is_deleted")
        and tool.name not in states.get(tool.business_system, {}).get("removed_tools", ())]


async def active_api_tools(db, settings):
    return filter_builtin_tools(await configured_api_tools(db, settings), await builtin_catalog_states(db))


def api_url(settings, origin, path):
    """严格限定管理员配置的测试站点，模型参数不能改变主机、路径或请求头"""
    if origin not in settings.business_api_allowed_origins or origin not in {
        "https://ams-test.uparcel.cn", "https://wms-test.uparcel.cn", "https://oms-test.uparcel.cn"}:
        raise AppError(403, "business_origin_denied", "只允许指定的业务测试环境")
    parts = urlsplit(path)
    prefix = "/oms/" if origin == "https://oms-test.uparcel.cn" else "/wms/"
    if (not path.startswith(prefix) or parts.scheme or parts.netloc or parts.query or parts.fragment
        or any(value in path for value in ("..", "\\", "%", "\r", "\n"))):
        raise AppError(422, "business_path_invalid", "业务API路径配置无效")
    return origin + path


async def api_request(client, settings, tool, token, path, *, method="GET", parameters=None, query=None, user_agent=None,
    rejection_message="业务API未确认成功，请核对账号权限及查询条件"):
    url = api_url(settings, tool.origin, path)
    headers = {"x-system-code": tool.system, "language": "zh", "Cookie": ""}
    if user_agent:
        headers["User-Agent"] = user_agent
    if token is not None:
        headers["Authorization"] = token.get_secret_value()
    try:
        async with client.stream(method, url, headers=headers, follow_redirects=False,
            params={**(query or {}), **(parameters or {})} if method == "GET" else query,
            json=parameters if method == "POST" else None, timeout=15) as response:
            if response.status_code in {401, 403}:
                raise AppError(403, "business_api_denied", "业务API拒绝访问，请前往个人资料核对业务授权及权限")
            if response.status_code != 200:
                raise AppError(502, "business_api_unavailable", "业务测试API暂不可用，不自动重试")
            raw = bytearray()
            async for chunk in response.aiter_bytes():
                raw.extend(chunk)
                if len(raw) > 1048576:
                    raise AppError(502, "business_api_result_too_large", "业务API响应超过限制")
        value = json.loads(raw)
    except (httpx.RequestError, TimeoutError):
        raise AppError(503, "business_api_unavailable", "业务测试API连接失败，不自动重试") from None
    except (ValueError, RecursionError):
        raise AppError(502, "business_api_response_invalid", "业务API未返回有效JSON") from None
    if not isinstance(value, dict) or type(value.get("code")) is not int or value["code"] != 1:
        raise AppError(403, "business_api_rejected", rejection_message)
    return value.get("data")


def render_parameters(value, arguments, binding):
    if isinstance(value, dict):
        if set(value) == {"$arg"}:
            return arguments[value["$arg"]]
        if set(value) == {"$binding"} and value["$binding"] == "id":
            return binding["id"]
        return {key: render_parameters(item, arguments, binding) for key, item in value.items()}
    if isinstance(value, list):
        return [render_parameters(item, arguments, binding) for item in value]
    return value


STATUS_TOOLS = {"wms_inbound_status_counts", "wms_outbound_status_counts"}
WINDOW_TOOLS = STATUS_TOOLS | {"wms_inbound_window", "wms_outbound_window", "wms_exception_window", "wms_return_window"}


def check_window(arguments, scope):
    for key, resources in (("warehouse_id", "warehouses"), ("owner_id", "owners")):
        value = arguments[key]
        if not value.isascii() or not value.isdecimal() or value.startswith("0") or int(value) >= 2**63:
            raise AppError(422, "business_resource_invalid", "请提供有效的仓库和货主 ID")
        if scope.get("binding_error") or not (scope.get(resources + "_all") or
                any(item["id"] == value for item in scope.get(resources, []))):
            raise AppError(403, "business_resource_denied", "当前账号无权查询指定仓库或货主")
    try:
        start, end = (datetime.strptime(arguments[key], "%Y-%m-%d %H:%M:%S") for key in ("start_time", "end_time"))
    except ValueError:
        raise AppError(422, "business_window_invalid", "创建时间格式应为 YYYY-MM-DD HH:mm:ss") from None
    if start > end:
        raise AppError(422, "business_window_invalid", "开始时间不能晚于结束时间")


def return_media_refs(attachments):
    # 退件管理同时返回签收和拍照附件，只保留拍照节点的文件中心引用。
    if not isinstance(attachments, list):
        raise AppError(502, "business_api_response_invalid", "退件附件列表格式异常")
    refs = []
    for item in attachments:
        if not isinstance(item, dict):
            raise AppError(502, "business_api_response_invalid", "退件附件格式异常")
        if str(item.get("type")) != "2" or str(item.get("attachType")) not in {"7", "8"}:
            continue
        file_id = str(item.get("fileId"))
        if file_id.isascii() and file_id.isdecimal() and len(file_id) <= 19 and int(file_id) > 0:
            refs.append(dict(file_id=file_id, kind="photo" if str(item["attachType"]) == "7" else "video"))
    return refs


async def call_api_tool(client, settings, tool, arguments, scope, token):
    """业务系统负责数据权限；通过配置的身份站点核对Token主体，结果仅按配置字段返回模型"""
    validate_value(arguments, tool.inputSchema)
    arguments = {**{name: prop["default"] for name, prop in tool.inputSchema.get("properties", {}).items()
        if "default" in prop}, **arguments}
    if not scope["binding"] or scope["source_changed"]:
        raise AppError(403, "business_binding_required", "请先核对并绑定有效业务账号")
    if tool.name in WINDOW_TOOLS:
        check_window(arguments, scope)
    if tool.name in {"oms_query_returns", "wms_returns_by_tracking", "wms_return_receipts"}:
        if not arguments.get("return_no", arguments.get("tracking_no", "")).strip():
            raise AppError(422, "business_number_invalid", "请提供完整的退件单号或跟踪号")
    try:
        parameters = render_parameters(tool.parameters, arguments, scope["binding"])
        query = render_parameters(tool.query, arguments, scope["binding"])
    except KeyError:
        raise AppError(503, "business_tool_config_invalid", "工具参数模板引用了未提供的参数") from None
    async with asyncio.timeout(30):
        identity = await api_request(client, settings, tool.identity_site or tool, token, "/wms/user/getInfo")
        user = identity.get("user") if isinstance(identity, dict) else None
        if (not isinstance(user, dict) or str(user.get("id")) != scope["binding"]["id"]
            or str(user.get("status")) != "0" or user.get("hasProxyOwnerLogin") is True):
            raise AppError(403, "business_api_identity_mismatch", "业务授权账号与绑定账号不一致、已停用或为代登录身份，请重新授权")
        data = await api_request(client, settings, tool, token, tool.path, method=tool.method, parameters=parameters, query=query)
        if tool.name in STATUS_TOOLS:
            if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
                raise AppError(502, "business_api_response_invalid", "状态统计格式异常")
            groups = []
            for row in data:
                count = str(row.get("count"))
                if not count.isascii() or not count.isdecimal() or len(count) > 19 or row.get("optStatus") is None:
                    raise AppError(502, "business_api_response_invalid", "状态或数量异常")
                groups.append({**{key: row[key] for key in tool.row_fields if key in row}, "count": int(count)})
            result = dict(groups=groups)
            if len(encoded(result)) > 60000:
                raise AppError(502, "business_tool_result_too_large", "统计结果超过限制")
            return result
        if (not isinstance(data, dict) or not isinstance(data.get("rows"), list)
            or len(data["rows"]) > 20 or any(not isinstance(row, dict) for row in data["rows"])):
            raise AppError(502, "business_api_response_invalid", "业务API分页结果格式异常或超过20条")
        result = {name: data.get(name) for name in ("total", "current", "size")}
        result["rows"] = [{name: row[name] for name in tool.row_fields if name in row} for row in data["rows"]]
        if tool.name in WINDOW_TOOLS and any(
            str(row.get("warehouseId")) != arguments["warehouse_id"] or str(row.get("ownerId")) != arguments["owner_id"]
            for row in result["rows"]
        ):
            raise AppError(502, "business_scope_mismatch", "业务清单与指定仓库或货主不符")
        if tool.name == "wms_return_receipts":
            for source, target in zip(data["rows"], result["rows"]):
                target["media_refs"] = return_media_refs(source.get("attachmentList"))
        if tool.pagination:
            # 业务分页计数字段为Long，兼容业务端序列化出的十进制整数字符串
            for name in ("total", "current", "size"):
                value = data.get(name)
                if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 19:
                    value = int(value)
                if type(value) is not int or value < (0 if name == "total" else 1):
                    raise AppError(502, "business_api_response_invalid", "业务API分页计数格式异常")
                result[name] = value
            requested_size = parameters.get("pageSize") if tool.method == "GET" else query.get("pageSize", parameters.get("pageSize"))
            if result["current"] != arguments["page"] or result["size"] != requested_size:
                raise AppError(502, "business_api_response_invalid", "业务API返回页码或每页数量与请求不一致")
            result["has_more"] = result["current"] * result["size"] < result["total"]
            result["next_page"] = result["current"] + 1 if result["has_more"] else None
            result["returned"] = len(result["rows"])
        for field, path in tool.dictionaries.items():
            if not result["rows"]:
                break
            entries = await api_request(client, settings, tool, token, path)
            if not isinstance(entries, list) or any(not isinstance(item, dict) for item in entries):
                raise AppError(502, "business_api_response_invalid", "业务字典API结果格式异常")
            labels = {str(item.get("dictValue")): item.get("dictLabel") for item in entries}
            for row in result["rows"]:
                if field in row:
                    row[field + "Label"] = labels.get(str(row[field]))
    if len(encoded(result)) > 60000:
        raise AppError(502, "business_tool_result_too_large", "工具结果超过限制，请缩小查询范围")
    return result
