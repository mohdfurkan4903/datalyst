import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from anyio import to_thread
from fastapi import FastAPI, Request

from datalyst import __version__, telemetry
from datalyst.api.body_limits import as_size, body_limit_of
from datalyst.api.breaking_off import break_off_if_failed
from datalyst.api.deps import AppServices
from datalyst.api.errors import (
    error_response,
    install_error_handlers,
    unexpected_error,
)
from datalyst.api.routers import (
    admin,
    audit,
    auth,
    catalog,
    files,
    groups,
    health,
    knowledge,
    memory,
    oauth,
    pdf,
    questions,
    reading_aloud,
    s3,
    settings,
    sheets,
    sources,
    suggestions,
    tokens,
    traces,
)
from datalyst.config import BootSettings, get_boot_settings
from datalyst.core.exceptions import brief
from datalyst.metastore import Metastore
from datalyst.services import AnalystRegistry, ConfigService, QuestionService

logger = logging.getLogger("datalyst.api")


def build_services(
    boot: BootSettings,
    metastore: Metastore,
    config: ConfigService | None = None,
    registry: AnalystRegistry | None = None,
) -> AppServices:
    from datalyst.bootstrap import build_auth, build_registry

    config = config or ConfigService(metastore)
    registry = registry or build_registry(metastore, config)
    return AppServices(
        metastore=metastore,
        config=config,
        auth=build_auth(metastore, config),
        registry=registry,
        questions=QuestionService(metastore, registry, config),
        boot=boot,
    )


# Most of them only wait for the AI model. Files and databases have their own limits.
REQUESTS_AT_ONCE = 200


def _who_and_why(request: Request) -> str:
    """The person, and for a refused request what they were told."""
    user_id = getattr(request.state, "user_id", None)
    refused = getattr(request.state, "refused", None)
    who = f" user={user_id}" if user_id else ""
    return f"{who} refused: {brief(refused)}" if refused else who


def create_app(services: AppServices | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        to_thread.current_default_thread_limiter().total_tokens = REQUESTS_AT_ONCE
        owned = services is None
        if owned:
            from datalyst.bootstrap import open_ready_metastore, start_tracing

            boot = get_boot_settings()
            metastore = open_ready_metastore(boot)
            app.state.services = build_services(boot, metastore)
            start_tracing("datalyst-api", metastore, app.state.services.config)
        else:
            app.state.services = services
        try:
            async with mcp.session_manager.run():
                yield
        finally:
            if owned:
                telemetry.shutdown()
                app.state.services.registry.close()
                app.state.services.metastore.close()

    app = FastAPI(title="Datalyst", version=__version__, lifespan=lifespan)
    if services is not None:
        app.state.services = services

    @app.middleware("http")
    async def body_limit(request: Request, call_next):
        """Refuse an oversized body before reading it: uploads are capped while
        streamed, but the framework would first store the whole request."""
        if request.method in ("POST", "PUT", "PATCH"):
            limit = body_limit_of(request)
            size = request.headers.get("content-length")
            if size is None or not size.isdigit():
                if request.headers.get("transfer-encoding"):
                    return error_response(
                        request, 411, "LengthRequired", "Send a Content-Length header."
                    )
            elif int(size) > limit:
                return error_response(
                    request,
                    413,
                    "TooLarge",
                    f"The request is larger than {as_size(limit)}.",
                )
        return await call_next(request)

    # The last one added runs first, so it also logs what the others refuse.
    @app.middleware("http")
    async def request_log(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        request.state.request_id = request_id[:64]
        token = telemetry.request_id.set(request.state.request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
            response.body_iterator = break_off_if_failed(
                response.body_iterator, request
            )
        except Exception as e:  # noqa: BLE001 (logged with its traceback)
            # Answered here: an error that gets as far as the server makes it drop
            # the connection, and the caller's next request then fails too.
            response = unexpected_error(request, e)
        finally:
            telemetry.request_id.reset(token)
        response.headers["x-request-id"] = request_id
        logger.info(
            "%s %s %s %.0fms id=%s%s",
            request.method,
            request.url.path,
            response.status_code,
            (time.perf_counter() - started) * 1000,
            request_id,
            _who_and_why(request),
        )
        return response

    from datalyst.mcp_server.server import mount

    mcp = mount(app, lambda: app.state.services)
    install_error_handlers(app)
    for module in (
        health,
        auth,
        files,
        pdf,
        sheets,
        s3,
        sources,
        catalog,
        suggestions,
        knowledge,
        memory,
        questions,
        reading_aloud,
        admin,
        groups,
        settings,
        audit,
        traces,
        tokens,
        oauth,
    ):
        app.include_router(module.router)
    return app
