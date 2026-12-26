"""The commands that start a service and run until it is stopped."""

import os
import signal
import threading
from typing import Annotated

import typer

from datalyst import telemetry
from datalyst.bootstrap import build_worker, start_tracing
from datalyst.cli.logs import LogLevel, configure_logging, server_log_config
from datalyst.cli.process import ready_metastore
from datalyst.config import get_boot_settings, resolve
from datalyst.services import ConfigService
from datalyst.sync import SyncWorker

LogLevelOption = Annotated[
    LogLevel, typer.Option(help="Logging level.", case_sensitive=False)
]


def api(
    host: Annotated[str, typer.Option(help="Interface to listen on.")] = "127.0.0.1",
    port: Annotated[
        int, typer.Option(help="Port to listen on.", min=1, max=65535)
    ] = 8000,
    workers: Annotated[int, typer.Option(help="Worker processes.", min=1)] = 1,
    log_level: LogLevelOption = LogLevel.INFO,
) -> None:
    import uvicorn

    configure_logging(log_level)
    with ready_metastore():
        # Say what is wrong here: in the server it would be a long trace, or only
        # every request would fail.
        resolve({}, os.environ)
    uvicorn.run(
        "datalyst.api:create_app",
        factory=True,
        host=host,
        port=port,
        workers=workers,
        log_level=log_level.value,
        log_config=server_log_config(log_level),
        access_log=False,  # the app itself logs each request, with its id
    )


def worker(
    once: Annotated[bool, typer.Option(help="Process queued jobs, then exit.")] = False,
    log_level: LogLevelOption = LogLevel.INFO,
) -> None:
    configure_logging(log_level)
    with ready_metastore() as metastore:
        config = ConfigService(metastore)
        start_tracing("datalyst-worker", metastore, config)
        try:
            sync_worker = build_worker(metastore, config)
            if once:
                _do_waiting_jobs(sync_worker)
            else:
                _run_until_stopped(sync_worker)
        finally:
            telemetry.shutdown()


def _do_waiting_jobs(sync_worker: SyncWorker) -> None:
    try:
        processed = sync_worker.drain()
    finally:
        sync_worker.close()
    typer.echo(f"Processed {processed} job(s).")


def _run_until_stopped(sync_worker: SyncWorker) -> None:
    stop = threading.Event()
    for stop_signal in (signal.SIGINT, signal.SIGTERM):
        signal.signal(stop_signal, lambda *_: stop.set())
    sync_worker.run(stop)


def mcp(log_level: LogLevelOption = LogLevel.WARNING) -> None:
    import anyio

    from datalyst.api import build_services
    from datalyst.mcp_server.server import serve_stdio

    # stdout carries the protocol: logs go to stderr only.
    configure_logging(log_level)
    access_token = os.environ.get("DATALYST_ACCESS_TOKEN", "").strip()
    if not access_token:
        typer.echo(
            "Set DATALYST_ACCESS_TOKEN to an access token created in Datalyst "
            "under Connect AI tools.",
            err=True,
        )
        raise typer.Exit(2)
    boot = get_boot_settings()
    with ready_metastore() as metastore:
        services = build_services(boot, metastore)
        start_tracing("datalyst-mcp", metastore, services.config)
        try:
            anyio.run(serve_stdio, services, access_token)
        finally:
            telemetry.shutdown()
            services.registry.close()
