import logging
from typing import Any

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg.errors import ForeignKeyViolation, NumericValueOutOfRange
from starlette.exceptions import HTTPException

from datalyst.api import invalid_requests
from datalyst.core import disk
from datalyst.core.exceptions import DISK_FULL, DatalystError, brief
from datalyst.services.public_errors import (
    DATABASE_DOWN,
    UNEXPECTED,
    public_message,
    status_for,
)

logger = logging.getLogger(__name__)

_FRAMEWORK_ERRORS = {404: "NotFoundError", 405: "MethodNotAllowed"}
_FRAMEWORK_MESSAGES = {
    404: "There is nothing at this address.",
    405: "This address doesn't take that kind of request.",
}


def error_response(
    request: Request,
    status: int,
    kind: str,
    message: str,
    conversation_id: int | None = None,
) -> JSONResponse:
    reference = getattr(request.state, "request_id", None)
    request.state.refused = message  # for the line this request gets in the log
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
        return error_response(
            request,
            422,
            "ValidationError",
            invalid_requests.message(error.errors()),
        )

    @app.exception_handler(OSError)
    async def file_problem(request: Request, error: OSError) -> JSONResponse:
        if disk.is_full(error):
            return _disk_full(request)
        return unexpected_error(request, error)

    @app.exception_handler(HTTPException)
    async def refused_by_framework(
        request: Request, error: HTTPException
    ) -> JSONResponse:
        """No such address, the wrong method, or a body that can't be read."""
        if disk.is_full(error):  # where an upload is kept while it arrives
            return _disk_full(request)
        kind = _FRAMEWORK_ERRORS.get(error.status_code, "RequestError")
        message = _FRAMEWORK_MESSAGES.get(error.status_code, str(error.detail))
        response = error_response(request, error.status_code, kind, message)
        response.headers.update(error.headers or {})
        return response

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


def _disk_full(request: Request) -> JSONResponse:
    logger.error("%s %s failed: the disk is full", request.method, request.url.path)
    return error_response(request, 507, "DiskFullError", DISK_FULL)


def unexpected_error(request: Request, error: Exception) -> JSONResponse:
    logger.error(
        "%s %s failed unexpectedly",
        request.method,
        request.url.path,
        exc_info=(type(error), error, error.__traceback__),
    )
    return error_response(request, 500, "InternalError", UNEXPECTED)
