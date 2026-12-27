"""Every failure the API can return, all in the same JSON shape."""

import logging
import math

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

log = logging.getLogger(__name__)


class ApiError(Exception):
    status = 500
    code = "internal_error"
    retryable = False

    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.message = message
        self.retry_after = retry_after


class InvalidRequest(ApiError):
    status, code = 400, "invalid_request"


class CursorExpired(ApiError):
    status, code = 410, "cursor_expired"


class TooManyRequests(ApiError):
    status, code, retryable = 429, "too_many_requests", True


class ChirpError(ApiError):
    status, code = 502, "chirp_error"


class ChirpUnavailable(ApiError):
    status, code, retryable = 503, "chirp_unavailable", True


def _reply(status: int, code: str, message: str, retryable=False, retry_after=None):
    headers = {"Retry-After": str(math.ceil(retry_after))} if retry_after else None
    body = {"error": {"code": code, "message": message, "retryable": retryable}}
    return JSONResponse(body, status_code=status, headers=headers)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error(_: Request, e: ApiError):
        return _reply(e.status, e.code, e.message, e.retryable, e.retry_after)

    @app.exception_handler(RequestValidationError)
    async def bad_input(_: Request, e: RequestValidationError):
        problems = [f"{'.'.join(map(str, p['loc'][1:]))}: {p['msg']}" for p in e.errors()]
        return _reply(400, "invalid_request", "; ".join(problems))

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, e: HTTPException):
        code = {404: "not_found", 405: "method_not_allowed"}.get(e.status_code, "http_error")
        return _reply(e.status_code, code, str(e.detail))

    @app.exception_handler(Exception)
    async def unexpected(_: Request, e: Exception):
        log.error("Unexpected error", exc_info=e)
        return _reply(500, "internal_error", "Something went wrong on our side.")
