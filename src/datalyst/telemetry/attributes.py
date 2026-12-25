"""What a span may hold: OpenTelemetry takes only plain values, and long texts are
cut short."""

import json
from typing import Any

from opentelemetry.trace import Span, Status, StatusCode

MAX_TEXT = 8_000
MAX_PROMPT = 60_000

_CUT = "... (truncated)"


def set_attributes(span: Span, **attributes: Any) -> None:
    """Values that are None are left out."""
    if not span.is_recording():
        return
    for key, value in attributes.items():
        if value is not None:
            span.set_attribute(key, _allowed_value(value))


def fail(span: Span, message: str) -> None:
    span.set_status(Status(StatusCode.ERROR, message[:MAX_TEXT]))


def text(value: str, limit: int = MAX_TEXT) -> str:
    return value if len(value) <= limit else value[: limit - len(_CUT)] + _CUT


def json_text(value: Any, limit: int = MAX_PROMPT) -> str:
    return text(json.dumps(value, default=str, ensure_ascii=False), limit)


def _allowed_value(value: Any) -> Any:
    if isinstance(value, bool | int | float):
        return value
    if isinstance(value, str):
        return text(value)
    if isinstance(value, list | tuple | set):
        # A list may only hold values of one kind.
        if all(isinstance(item, str) for item in value):
            return [text(item) for item in value]
        if all(isinstance(item, bool | int | float) for item in value):
            return list(value)
    return json_text(value, MAX_TEXT)
