import logging
import uuid

from fastapi import Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)


def _safe_validation_errors(exc: RequestValidationError) -> list[dict]:
    """Return validation errors without echoing submitted values.

    Pydantic includes the offending ``input`` (and sometimes ``ctx``) in each
    error. Those values can contain prompts, passwords or file metadata, so
    only the location, message and error type are returned to the client.
    """
    safe_errors: list[dict] = []
    for error in exc.errors():
        safe_errors.append(
            {
                "loc": [str(part) for part in error.get("loc", [])],
                "msg": str(error.get("msg", "Invalid value")),
                "type": str(error.get("type", "value_error")),
            }
        )
    return safe_errors


async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error_code": f"ERR_{exc.status_code}",
            "message": exc.detail,
            "reference_id": str(uuid.uuid4()),
        },
        headers=exc.headers,
    )


async def validation_exception_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "error_code": "ERR_VALIDATION",
            "message": "Invalid request payload",
            "details": _safe_validation_errors(exc),
            "reference_id": str(uuid.uuid4()),
        },
    )


async def global_exception_handler(request: Request, exc: Exception):
    ref_id = str(uuid.uuid4())
    # Log the type only. Exception messages can contain prompt content or
    # database values and must never be written to logs or returned to clients.
    logger.error(
        "Unhandled server error reference=%s type=%s path=%s",
        ref_id,
        type(exc).__name__,
        request.url.path,
    )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "error_code": "ERR_INTERNAL",
            "message": "An unexpected internal server error occurred.",
            "reference_id": ref_id,
        },
    )
