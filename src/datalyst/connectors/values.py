"""The values of a database as JSON and back, with their types."""

import base64
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

_PLAIN = (str, int, float, bool, type(None))
# Exact types: a datetime is also a date.
_OUT: dict[type, tuple[str, Callable[[Any], Any]]] = {
    bytes: ("bytes", lambda v: base64.b64encode(v).decode()),
    datetime: ("datetime", datetime.isoformat),
    date: ("date", date.isoformat),
    time: ("time", time.isoformat),
    timedelta: ("timedelta", lambda v: [v.days, v.seconds, v.microseconds]),
    Decimal: ("decimal", str),
    UUID: ("uuid", str),
    list: ("list", lambda v: [pack(x) for x in v]),
    tuple: ("tuple", lambda v: [pack(x) for x in v]),
    dict: ("dict", lambda v: [[pack(k), pack(x)] for k, x in v.items()]),
}
_BACK: dict[str, Callable[[Any], Any]] = {
    "bytes": base64.b64decode,
    "datetime": datetime.fromisoformat,
    "date": date.fromisoformat,
    "time": time.fromisoformat,
    "timedelta": lambda v: timedelta(*v),
    "decimal": Decimal,
    "uuid": UUID,
    "list": lambda v: [unpack(x) for x in v],
    "tuple": lambda v: tuple(unpack(x) for x in v),
    "dict": lambda v: {unpack(k): unpack(x) for k, x in v},
}


def pack(value: Any) -> Any:
    if isinstance(value, _PLAIN):
        return value
    kind, out = _OUT.get(type(value), ("", str))
    return {"is": kind, "value": out(value)} if kind else str(value)


def unpack(value: Any) -> Any:
    if isinstance(value, dict):
        return _BACK[value["is"]](value["value"])
    return value
