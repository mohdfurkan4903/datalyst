import logging
from typing import Any

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg.errors import ForeignKeyViolation, NumericValueOutOfRange

from datalyst.core.exceptions import DatalystError, brief
from datalyst.services.public_errors import (
    DATABASE_DOWN,
    UNEXPECTED,
    public_message,
    status_for,
)

logger = logging.getLogger(__name__)


def error_response(
    request: Request,
    status: int,
    kind: str,
    message: str,
    conversation_id: int | None = None,
) -> JSONResponse:
    reference = getattr(request.state, "request_id", None)
    error: dict[str, Any] = {"type": kind, "message": message, "reference": reference}
    if conversation_id is not None:
        error["conversation_id"] = conversation_id
    return JSONResponse(
        status_code=status,
        content={"error": error},
        headers={"WWW-Authenticate": "Bearer"} if status == 401 else None,
    )


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(DatalystError)
    async def datalyst_error(request: Request, error: DatalystError) -> JSONResponse:
        status = status_for(error)
        if status >= 500:
            logger.error(
                "%s %s failed",
                request.method,
                request.url.path,
                exc_info=(type(error), error, error.__traceback__),
            )
        return error_response(
            request,
            status,
            type(error).__name__,
            public_message(error),
            error.conversation_id,
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(
        request: Request, error: RequestValidationError
    ) -> JSONResponse:
        problems = []
        for item in error.errors():
            field = ".".join(str(part) for part in item.get("loc", ())[1:])
            if field == "email" and item.get("type") == "value_error":
                problems.append("Enter a valid email address, such as ana@example.com.")
                continue
            problems.append(f"{field}: {item.get('msg')}" if field else item.get("msg"))
        return error_response(
            request,
            422,
            "ValidationError",
            brief("; ".join(problems) or "Invalid request."),
        )

    @app.exception_handler(psycopg.OperationalError)
    @app.exception_handler(psycopg.InterfaceError)
    async def database_down(request: Request, error: Exception) -> JSONResponse:
        logger.error(
            "%s %s failed: the metastore is not reachable: %s",
            request.method,
            request.url.path,
            brief(error),
        )
        return error_response(request, 503, "MetastoreError", DATABASE_DOWN)

    @app.exception_handler(ForeignKeyViolation)
    async def deleted_meanwhile(request: Request, error: Exception) -> JSONResponse:
        logger.info("Something was deleted during a request: %s", error)
        return error_response(
            request,
            404,
            "NotFoundError",
            "What this belongs to was just deleted. Reload the page.",
        )

    @app.exception_handler(NumericValueOutOfRange)
    async def number_too_large(request: Request, error: Exception) -> JSONResponse:
        return error_response(
            request, 422, "ValidationError", "A number in the request is too large."
        )

    @app.exception_handler(Exception)
    async def unexpected(request: Request, error: Exception) -> JSONResponse:
        return unexpected_error(request, error)


def unexpected_error(request: Request, error: Exception) -> JSONResponse:
    logger.error(
        "%s %s failed unexpectedly",
        request.method,
        request.url.path,
        exc_info=(type(error), error, error.__traceback__),
    )
    return error_response(request, 500, "InternalError", UNEXPECTED)
