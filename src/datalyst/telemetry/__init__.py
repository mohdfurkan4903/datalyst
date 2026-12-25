"""Tracing: every question, query and background job becomes an OpenTelemetry
trace whose spans show each step, AI call and database query with its timing.

Spans and the log lines written while they run are stored in the metastore, so
the web UI can show them without another tool; they can also be sent to any
OpenTelemetry collector (Jaeger, Grafana Tempo, Honeycomb...) by setting the
standard ``OTEL_EXPORTER_OTLP_ENDPOINT`` variable.
"""

from datalyst.telemetry.attributes import fail, set_attributes
from datalyst.telemetry.spans import (
    CHANNEL_MCP,
    CHANNEL_WEB,
    CHANNEL_WORKER,
    OPERATION_JOB,
    OPERATION_QUERY,
    OPERATION_QUESTION,
    SOURCE_ID,
    channel,
    current_trace_id,
    operation,
    query_span,
    request_id,
    step,
)
from datalyst.telemetry.tracing import (
    configure,
    record_prompts,
    shutdown,
    tracing_enabled,
)

__all__ = [
    "CHANNEL_MCP",
    "CHANNEL_WEB",
    "CHANNEL_WORKER",
    "OPERATION_JOB",
    "OPERATION_QUERY",
    "OPERATION_QUESTION",
    "SOURCE_ID",
    "channel",
    "configure",
    "current_trace_id",
    "fail",
    "operation",
    "query_span",
    "record_prompts",
    "request_id",
    "set_attributes",
    "shutdown",
    "step",
    "tracing_enabled",
]
