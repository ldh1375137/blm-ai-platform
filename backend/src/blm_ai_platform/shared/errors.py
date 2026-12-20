"""统一异常响应，隐藏请求输入和第三方错误正文"""

import logging
import traceback
from http import HTTPStatus
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from blm_ai_platform.shared.context import get_request_context


class AppError(Exception):
    """业务边界使用可对外公开的错误码和描述"""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.message = message


def error_response(request: Request, status_code: int, code: str, message: str, headers=None) -> JSONResponse:
    context = get_request_context(request)
    response_headers = dict(headers or {})
    response_headers.update({"X-Request-ID": context.request_id, "X-Trace-ID": context.trace_id})
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {"code": code, "message": message},
            "request_id": context.request_id,
            "trace_id": context.trace_id,
        },
        headers=response_headers,
    )


def register_exception_handlers(app: FastAPI, logger_name: str) -> None:
    """HTTP、参数和业务异常共用错误格式，未知异常只返回通用信息"""

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, error: AppError) -> JSONResponse:
        headers = {"WWW-Authenticate": "Bearer"} if error.status_code == 401 else None
        return error_response(request, error.status_code, error.code, error.message, headers)

    @app.exception_handler(HTTPException)
    async def handle_http_error(request: Request, error: HTTPException) -> JSONResponse:
        return error_response(
            request, error.status_code, f"http_{error.status_code}", HTTPStatus(error.status_code).phrase,
            error.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
        return error_response(request, 422, "invalid_request", "请求参数不合法")

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, error: Exception) -> JSONResponse:
        context = get_request_context(request)
        frames = traceback.extract_tb(error.__traceback__)
        logging.getLogger(logger_name).error(
            "unhandled_exception",
            extra={
                "request_id": context.request_id,
                "trace_id": context.trace_id,
                "exception_type": type(error).__name__,
                "stack": [f"{Path(frame.filename).name}:{frame.lineno}:{frame.name}" for frame in frames],
            },
        )
        return error_response(request, 500, "internal_error", "服务处理失败，请联系管理员并提供请求标识")
