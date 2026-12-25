import logging

from datalyst import telemetry
from datalyst.metastore import Metastore
from datalyst.services import ConfigService


def start_tracing(service: str, metastore: Metastore, config: ConfigService) -> None:
    """Record traces and log lines of this process in the metastore (and send
    traces to an OpenTelemetry collector if OTEL_EXPORTER_OTLP_ENDPOINT is set)."""
    from datalyst.telemetry.store import MetastoreLogHandler, MetastoreSpanExporter

    def is_enabled() -> bool:
        return config.current().tracing_enabled

    log_handler = MetastoreLogHandler(metastore.traces, service, enabled=is_enabled)
    root_logger = logging.getLogger()
    root_logger.addHandler(log_handler)

    def stop_storing_logs() -> None:
        root_logger.removeHandler(log_handler)
        log_handler.close()

    telemetry.configure(
        service,
        exporters=[MetastoreSpanExporter(metastore.traces, is_enabled)],
        enabled=is_enabled,
        record_prompts=lambda: config.current().tracing_record_prompts,
        cleanups=[stop_storing_logs],
    )
