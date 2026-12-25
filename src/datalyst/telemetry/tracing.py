import logging
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter

import datalyst

logger = logging.getLogger(__name__)

# OpenTelemetry waits five seconds, but people open a trace right after an answer.
MILLISECONDS_BETWEEN_SAVES = 500


@dataclass
class _Tracing:
    """What this process records. Without a provider, nothing."""

    provider: TracerProvider | None = None
    enabled: Callable[[], bool] = lambda: True
    record_prompts: Callable[[], bool] = lambda: True
    cleanups: list[Callable[[], None]] = field(default_factory=list)


_tracing = _Tracing()


def configure(
    service: str,
    *,
    exporters: Sequence[SpanExporter] = (),
    processors: Sequence[SpanProcessor] = (),
    enabled: Callable[[], bool] = lambda: True,
    record_prompts: Callable[[], bool] = lambda: True,
    otlp: bool = True,
    cleanups: Sequence[Callable[[], None]] = (),
) -> TracerProvider:
    """Start tracing for this process. ``enabled`` and ``record_prompts`` are
    read while running, so admins can change them without a restart."""
    shutdown()
    provider = TracerProvider(
        resource=Resource.create(
            {"service.name": service, "service.version": datalyst.__version__}
        )
    )
    for exporter in exporters:
        provider.add_span_processor(
            BatchSpanProcessor(
                exporter, schedule_delay_millis=MILLISECONDS_BETWEEN_SAVES
            )
        )
    for processor in processors:
        provider.add_span_processor(processor)
    if otlp and _has_collector_address():
        _send_to_collector(provider)
    _tracing.provider = provider
    _tracing.enabled = enabled
    _tracing.record_prompts = record_prompts
    _tracing.cleanups = list(cleanups)
    return provider


def shutdown() -> None:
    """Send what is still buffered and stop tracing."""
    provider, cleanups = _tracing.provider, _tracing.cleanups
    _tracing.provider, _tracing.cleanups = None, []
    if provider is not None:
        provider.shutdown()
    for cleanup in cleanups:
        cleanup()


def tracing_enabled() -> bool:
    return _tracing.provider is not None and _is_on(_tracing.enabled)


def record_prompts() -> bool:
    return tracing_enabled() and _is_on(_tracing.record_prompts)


def tracer() -> trace.Tracer:
    if _tracing.provider is None:
        return trace.NoOpTracer()
    return _tracing.provider.get_tracer("datalyst", datalyst.__version__)


def _is_on(setting: Callable[[], bool]) -> bool:
    try:
        return bool(setting())
    except Exception:
        logger.debug("Could not read a tracing setting", exc_info=True)
        return False


def _has_collector_address() -> bool:
    return bool(
        os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
        or os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
    )


def _send_to_collector(provider: TracerProvider) -> None:
    try:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
            OTLPSpanExporter,
        )
    except ImportError:
        logger.warning(
            "OTEL_EXPORTER_OTLP_ENDPOINT is set, but the OTLP exporter is not "
            "installed; install datalyst[otlp] to send traces to a collector."
        )
        return
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    logger.info("Sending traces to an OpenTelemetry collector as well")
