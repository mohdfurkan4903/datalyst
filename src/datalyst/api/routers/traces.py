import re
from typing import Annotated, Literal

from fastapi import APIRouter, Path, Query

from datalyst.api.deps import Admin, CurrentUser, Services
from datalyst.core.exceptions import NotFoundError
from datalyst.core.models import LogEntry, SpanRecord, TraceDetail, TraceSummary

router = APIRouter(prefix="/api", tags=["traces"])

HIDDEN = "Failed. An admin can see the details in this trace."
TraceId = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
Level = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
_FIRST_LINE = re.compile(r"[^\n]*")


@router.get("/traces")
def list_traces(
    user: CurrentUser,
    app: Services,
    operation: Literal["question", "query", "job"] | None = None,
    status: Literal["ok", "error"] | None = None,
    source_id: int | None = None,
    search: Annotated[str | None, Query(max_length=200)] = None,
    channel: Literal["web", "mcp", "worker"] | None = None,
    everyone: bool = False,
    user_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[TraceSummary]:
    """Traced operations, newest first: the caller's own, or anyone's for admins
    (background jobs belong to no user, so only admins see them)."""
    if (everyone or user_id is not None) and not user.is_admin:
        user.require_admin()
    owner = None if everyone else (user_id if user_id is not None else user.user.id)
    return app.metastore.traces.list(
        user_id=owner,
        operation=operation,
        status=status,
        source_id=source_id,
        search=search or None,
        channel=channel,
        limit=limit,
        offset=offset,
    )


@router.get("/traces/{trace_id}")
def get_trace(trace_id: TraceId, user: CurrentUser, app: Services) -> TraceDetail:
    """Every step of a trace with its timing, and the log lines written during it.
    Users see their own traces without internal error details; admins see all."""
    detail = app.metastore.traces.get(trace_id)
    if user.is_admin:
        return detail
    if detail.trace.user_id != user.user.id:
        raise NotFoundError(f"Trace {trace_id} does not exist.")
    return TraceDetail(
        trace=detail.trace,
        spans=[_without_internals(span) for span in detail.spans],
        logs=[_first_line(entry) for entry in detail.logs],
    )


@router.get("/logs")
def logs(
    _: Admin,
    app: Services,
    level: Level = "INFO",
    service: Annotated[str | None, Query(max_length=100)] = None,
    search: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[LogEntry]:
    """Recent log lines of the API and workers: warnings and errors from
    anywhere, and everything written while a trace was recorded."""
    return app.metastore.traces.logs(
        min_level=level,
        service=service or None,
        search=search or None,
        limit=limit,
        offset=offset,
    )


def _without_internals(span: SpanRecord) -> SpanRecord:
    """Exceptions can carry provider responses, hosts and stack traces: the
    server keeps those for admins, as it does in API errors."""
    if not any(event["name"] == "exception" for event in span.events):
        return span
    events = [
        {
            **event,
            "attributes": {
                key: value
                for key, value in event.get("attributes", {}).items()
                if key == "exception.type"
            },
        }
        if event["name"] == "exception"
        else event
        for event in span.events
    ]
    return span.model_copy(update={"status_message": HIDDEN, "events": events})


def _first_line(entry: LogEntry) -> LogEntry:
    match = _FIRST_LINE.match(entry.message)
    return entry.model_copy(update={"message": match.group(0) if match else ""})
