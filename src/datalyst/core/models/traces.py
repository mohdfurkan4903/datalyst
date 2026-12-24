from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class SpanRecord(BaseModel):
    """One timed step of a trace, as stored: an OpenTelemetry span."""

    trace_id: str
    span_id: str
    parent_span_id: str | None = None
    name: str
    service: str
    status: str = "unset"
    status_message: str | None = None
    started_at: datetime
    duration_ms: float
    attributes: dict[str, Any] = Field(default_factory=dict)
    events: list[dict[str, Any]] = Field(default_factory=list)


class TraceSummary(BaseModel):
    """A traced operation (a question, a query or a background job)."""

    trace_id: str
    operation: str
    name: str
    user_id: int | None = None
    source_id: int | None = None
    service: str
    status: str
    summary: str | None = None
    channel: str = "web"
    started_at: datetime
    duration_ms: float
    spans: int = 0
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    queries: int = 0
    errors: int = 0


class LogEntry(BaseModel):
    id: int | None = None
    created_at: datetime
    level: str
    logger: str
    message: str
    service: str
    trace_id: str | None = None
    span_id: str | None = None


class TraceDetail(BaseModel):
    trace: TraceSummary
    spans: list[SpanRecord] = Field(default_factory=list)
    logs: list[LogEntry] = Field(default_factory=list)


class LLMUsage(BaseModel):
    purpose: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    duration_ms: int | None = None
