import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import Request, Response

from app.core.errors import error_response

logger = logging.getLogger("codeguard")
SAFE_ID = re.compile(r"[A-Za-z0-9-]{1,64}")


def add_security_headers(response: Response, request: Request) -> None:
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
    if request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"


async def request_context(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    supplied = request.headers.get("x-request-id", "")
    request_id = supplied if SAFE_ID.fullmatch(supplied) else str(uuid.uuid4())
    request.state.request_id = request_id
    start = time.perf_counter()

    try:
        resources = getattr(request.app.state, "resources", None)
        if resources is not None:
            client_ip = request.client.host if request.client else "unknown"
            rate_key = f"codeguard:rate:{client_ip}:{int(time.time()) // 60}"
            try:
                count = await resources.redis.incr(rate_key)
                if count == 1:
                    await resources.redis.expire(rate_key, 60)
                if count > 120:
                    response = Response(
                        content='{"detail":"Too many requests"}',
                        status_code=429,
                        media_type="application/json",
                    )
                    response.headers["Retry-After"] = "60"
                    response.headers["X-Request-ID"] = request_id
                    add_security_headers(response, request)
                    return response
            except Exception:
                logger.warning("rate_limit_unavailable", extra={"request_id": request_id})

        response = await call_next(request)
    except Exception as exc:
        logger.error(
            "unhandled_error",
            extra={"request_id": request_id, "error_type": type(exc).__name__},
        )
        response = error_response(
            500,
            "internal_error",
            "Internal server error",
            request_id,
        )

    response.headers["X-Request-ID"] = request_id
    add_security_headers(response, request)
    logger.info(
        "request",
        extra={
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "status": response.status_code,
            "duration_ms": round((time.perf_counter() - start) * 1000, 2),
        },
    )
    return response
