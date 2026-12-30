"""按授权身份执行只读业务 API 调用，裁剪返回字段"""

import asyncio
from datetime import datetime

from blm_ai_platform.shared.business_contracts import STATUS_TOOLS, WINDOW_TOOLS, window_resources
from blm_ai_platform.shared.business_http import api_request
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.tool_schema import encoded, validate_value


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


def check_window(arguments, scope):
    window_resources(arguments, scope)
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
            or str(user.get("status")) != "0" or (tool.business_system != "OMS" and user.get("hasProxyOwnerLogin") is True)):
            raise AppError(403, "business_api_identity_mismatch", "业务授权账号与绑定账号不一致、已停用或为代登录身份，请重新授权")
        if tool.business_system == "OMS" and (not scope.get("oms_owner_id")
                or str(user.get("ownerId")) != scope["oms_owner_id"] or user.get("hasProxyOwnerLogin") is not True):
            raise AppError(403, "oms_owner_mismatch", "OMS 货主身份不匹配，请重新授权")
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
        if tool.business_system == "OMS" and any(
            "ownerId" in row and str(row["ownerId"]) != scope["oms_owner_id"] for row in data["rows"]
        ):
            raise AppError(403, "oms_owner_mismatch", "OMS 返回数据与授权货主不符")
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
