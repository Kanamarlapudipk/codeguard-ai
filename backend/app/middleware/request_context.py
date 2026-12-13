import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import Request, Response

from app.core.errors import error_response

logger = logging.getLogger("codeguard")
SAFE_ID = re.compile(r"[A-Za-z0-9-]{1,64}")


async def request_context(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    supplied = request.headers.get("x-request-id", "")
    request_id = supplied if SAFE_ID.fullmatch(supplied) else str(uuid.uuid4())
    request.state.request_id = request_id
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception as exc:
        # Log the type only; exception messages can carry secrets.
        logger.error(
            "unhandled_error",
            extra={"request_id": request_id, "error_type": type(exc).__name__},
        )
        response = error_response(500, "internal_error", "Internal server error", request_id)
    response.headers["X-Request-ID"] = request_id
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
