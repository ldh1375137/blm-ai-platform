"""输出不包含请求正文、凭据和查询参数的 JSON 日志"""

import json
import logging
from datetime import datetime, timezone

from blm_ai_platform.shared.context import request_context
from blm_ai_platform.shared.settings import ServiceSettings


class JsonFormatter(logging.Formatter):
    """只输出约定的结构化字段"""

    def __init__(self, settings: ServiceSettings) -> None:
        super().__init__()
        self.service = settings.service_name
        self.environment = settings.environment

    def format(self, record: logging.LogRecord) -> str:
        context = request_context.get()
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "service": self.service,
            "environment": self.environment,
            "event": record.getMessage(),
            "request_id": getattr(record, "request_id", context.request_id if context else None),
            "trace_id": getattr(record, "trace_id", context.trace_id if context else None),
        }
        for field in ("method", "route", "status_code", "duration_ms", "exception_type", "stack"):
            if hasattr(record, field):
                payload[field] = getattr(record, field)
        return json.dumps(payload, ensure_ascii=False)


class SafeServerExceptionFilter(logging.Filter):
    """防止服务器在统一处理后再次输出包含异常原文的堆栈"""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.exc_info:
            record.msg = "ASGI application error; see structured error log"
            record.args = ()
            record.exc_info = None
            record.exc_text = None
        return True


def configure_logging(settings: ServiceSettings) -> str:
    """每个服务使用独立日志器，不修改应用外部的根日志配置"""
    name = f"blm_ai_platform.{settings.service_name}"
    logger = logging.getLogger(name)
    logger.setLevel(settings.log_level)
    logger.propagate = False
    for existing in logger.handlers[:]:
        logger.removeHandler(existing)
        existing.close()
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter(settings))
    logger.addHandler(handler)
    logging.getLogger("uvicorn.access").disabled = True
    server_logger = logging.getLogger("uvicorn.error")
    if not any(isinstance(item, SafeServerExceptionFilter) for item in server_logger.filters):
        server_logger.addFilter(SafeServerExceptionFilter())
    return name
