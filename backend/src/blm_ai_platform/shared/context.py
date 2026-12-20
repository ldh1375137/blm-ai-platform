"""隔离并传播每次请求的关联标识"""

import logging
import re
from contextvars import ContextVar
from dataclasses import dataclass
from time import perf_counter
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send


@dataclass
class RequestContext:
    """关联标识只用于追踪，不作为员工身份和授权依据"""

    request_id: str
    trace_id: str


request_context: ContextVar[RequestContext | None] = ContextVar("request_context", default=None)


def get_request_context(request: Request) -> RequestContext:
    return request.state.request_context


def adopt_internal_context(request: Request) -> None:
    """仅在服务认证通过后接收格式合法的上游追踪标识"""
    context = get_request_context(request)
    for field in ("request_id", "trace_id"):
        value = request.headers.get("X-" + field.replace("_", "-"))
        if value and re.fullmatch(r"[0-9a-f]{32}", value):
            setattr(context, field, value)


class RequestContextMiddleware:
    """为 HTTP 请求装配上下文和安全访问日志，兼容流式响应"""

    def __init__(self, app: ASGIApp, logger_name: str) -> None:
        self.app = app
        self.logger = logging.getLogger(logger_name)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        scope["headers"] = [
            (name, value) for name, value in scope.get("headers", [])
            if name.lower() not in {
                b"x-user-id", b"x-company-id", b"x-dept-id", b"x-department-id", b"x-roles", b"x-permissions",
            } and not name.lower().startswith(b"x-internal-")
        ]
        context = RequestContext(request_id=uuid4().hex, trace_id=uuid4().hex)
        scope.setdefault("state", {})["request_context"] = context
        token = request_context.set(context)
        started_at = perf_counter()
        status_code = 500

        async def send_with_context(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = context.request_id
                headers["X-Trace-ID"] = context.trace_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_context)
        finally:
            route = scope.get("route")
            self.logger.info(
                "request_completed",
                extra={
                    "method": scope["method"],
                    "route": getattr(route, "path", "<unmatched>"),
                    "status_code": status_code,
                    "duration_ms": round((perf_counter() - started_at) * 1000, 2),
                },
            )
            request_context.reset(token)
