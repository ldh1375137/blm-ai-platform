"""业务工具契约和受控测试站点，供目录和业务服务共同校验"""

from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.tool_schema import schema_check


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
            if item.business_system == "OMS":
                if (item.origin != "https://oms-test.uparcel.cn" or item.system != "OMS"
                        or not item.identity_site or item.identity_site.system != "OMS"):
                    raise ValueError()
            elif item.origin == "https://oms-test.uparcel.cn" or item.system == "OMS":
                raise ValueError()
            if item.identity_site is not None:
                api_url(settings, item.identity_site.origin, "/wms/user/getInfo")
            for field, path in item.dictionaries.items():
                if field not in item.row_fields:
                    raise ValueError()
                api_url(settings, item.origin, path)
        return tools
    except (ValueError, RecursionError):
        raise AppError(503, "business_tool_config_invalid", "业务API工具配置无效，请管理员核对") from None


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


STATUS_TOOLS = {"wms_inbound_status_counts", "wms_outbound_status_counts"}
RETURN_LOOKUPS = {
    "wms_query_returns": ("return_no", "returnNo"),
    "oms_query_returns": ("return_no", "returnNo"),
    "wms_return_receipts": ("return_no", "returnNo"),
    "wms_returns_by_tracking": ("tracking_no", "trackNo"),
}
WINDOW_TOOLS = STATUS_TOOLS | {"wms_inbound_window", "wms_outbound_window", "wms_exception_window", "wms_return_window"}


def window_resources(arguments, scope):
    """只委派已授权且本次查询实际使用的仓库和货主。"""
    selected = {}
    for key, resources in (("warehouse_id", "warehouses"), ("owner_id", "owners")):
        value = arguments.get(key)
        if not isinstance(value, str) or not value.isascii() or not value.isdecimal() or value.startswith("0") or len(value) > 19 or int(value) >= 2**63:
            raise AppError(422, "business_resource_invalid", "请提供有效的仓库和货主 ID")
        if scope.get("binding_error") or not (scope.get(resources + "_all") or
                any(item["id"] == value for item in scope.get(resources, []))):
            raise AppError(403, "business_resource_denied", "当前账号无权查询指定仓库或货主")
        selected[resources] = [dict(id=value)]
    return selected
