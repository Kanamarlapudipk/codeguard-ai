from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException


def error_response(
    status: int, code: str, message: str, request_id: str, headers: dict[str, str] | None = None
) -> JSONResponse:
    body = {"error": {"code": code, "message": message, "request_id": request_id}}
    return JSONResponse(body, status_code=status, headers=headers)


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        headers = dict(exc.headers) if exc.headers else None
        return error_response(
            exc.status_code, "http_error", str(exc.detail), request.state.request_id, headers
        )

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Never echo input values: they may contain passwords or source code.
        return error_response(
            422, "validation_error", "Request validation failed", request.state.request_id
        )

    async def unavailable(request: Request, exc: Exception) -> JSONResponse:
        return error_response(
            503, "service_unavailable", "Service temporarily unavailable", request.state.request_id
        )

    for error in (
        OperationalError,
        InterfaceError,
        PoolTimeoutError,
        RedisError,
        ConnectionError,
        TimeoutError,
    ):
        app.add_exception_handler(error, unavailable)
