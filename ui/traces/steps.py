from dataclasses import dataclass
from datetime import datetime

from ui.traces.spans import span_kind, step_label


@dataclass
class Step:
    span: dict
    depth: int  # how many steps it is part of
    offset_ms: float  # from the start of the trace

    @property
    def kind(self) -> str:
        return span_kind(self.span)

    @property
    def label(self) -> str:
        return step_label(self.span)


def ordered_steps(spans: list[dict]) -> list[Step]:
    """Spans as a tree, depth first and in time order, with start offsets."""
    if not spans:
        return []
    children = _children_by_parent(spans)
    trace_start = min(_started_at(span) for span in spans)
    steps: list[Step] = []

    def add_children(parent_id: str | None, depth: int) -> None:
        for span in sorted(
            children.get(parent_id, []), key=lambda span: span["started_at"]
        ):
            offset = _started_at(span) - trace_start
            steps.append(Step(span, depth, offset.total_seconds() * 1000))
            add_children(span["span_id"], depth + 1)

    add_children(None, 0)
    return steps


def _children_by_parent(spans: list[dict]) -> dict[str | None, list[dict]]:
    """Under None are those without a parent, or with one outside this trace."""
    known_ids = {span["span_id"] for span in spans}
    children: dict[str | None, list[dict]] = {}
    for span in spans:
        parent_id = span.get("parent_span_id")
        if parent_id not in known_ids:
            parent_id = None
        children.setdefault(parent_id, []).append(span)
    return children


def _started_at(span: dict) -> datetime:
    value = span["started_at"]
    return value if isinstance(value, datetime) else datetime.fromisoformat(value)
