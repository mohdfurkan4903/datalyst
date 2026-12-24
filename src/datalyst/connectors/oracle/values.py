from decimal import Decimal
from typing import Any

import oracledb


def plain_value(value: Any, *, whole_number: bool) -> Any:
    """``whole_number``: the column declares no decimals, so a value without any
    becomes an integer."""
    if isinstance(value, Decimal):
        if whole_number and value.is_finite() and value == value.to_integral_value():
            return int(value)
        return value
    if isinstance(value, oracledb.LOB):  # BFILE: a file on the server, left unread
        return "(file)"
    if value is None or isinstance(value, str | int | float | bytes):
        return value
    if isinstance(value, dict):  # JSON columns
        return {key: _plain_json(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain_json(item) for item in value]
    if isinstance(value, oracledb.IntervalYM):
        return f"{value.years} years {value.months} months"
    if type(value).__module__ in ("datetime", "builtins"):
        return value
    if hasattr(value, "tolist"):  # VECTOR columns
        return value.tolist()
    return str(value)  # object types


def _plain_json(value: Any) -> Any:
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return plain_value(value, whole_number=False)
