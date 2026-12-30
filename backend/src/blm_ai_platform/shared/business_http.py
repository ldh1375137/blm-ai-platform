"""业务授权及只读适配器共用的受限 HTTP 传输"""

import json

import httpx

from blm_ai_platform.shared.business_contracts import api_url
from blm_ai_platform.shared.errors import AppError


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
