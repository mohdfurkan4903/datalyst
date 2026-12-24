from datetime import datetime
from typing import Any

from datalyst.connectors.mongodb.shell.errors import ShellError
from datalyst.connectors.mongodb.shell.literals import milliseconds

Number = int | float


def add(left: Any, right: Any) -> Number:
    return _as_number(left) + _as_number(right)


def subtract(left: Any, right: Any) -> Number:
    return _as_number(left) - _as_number(right)


def multiply(left: Any, right: Any) -> Number:
    return _as_number(left) * _as_number(right)


def divide(left: Any, right: Any) -> Number:
    dividend, divisor = _as_number(left), _as_number(right)
    if not divisor:
        raise ShellError("Division by zero.")
    return dividend / divisor


def _as_number(value: Any) -> Number:
    """A date counts as its milliseconds, as in JavaScript."""
    if isinstance(value, datetime):
        return milliseconds(value)
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ShellError("Only numbers and dates can be calculated with.")
    return value
