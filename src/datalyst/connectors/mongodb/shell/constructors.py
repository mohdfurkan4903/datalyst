import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any

from bson import Decimal128, Int64, ObjectId
from bson.errors import BSONError

from datalyst.connectors.mongodb.shell.errors import ShellError
from datalyst.connectors.mongodb.shell.literals import (
    date_from,
    number_from,
    regex_from,
)

INVALID_VALUE = (BSONError, ValueError, TypeError, ArithmeticError, OverflowError)


def _object_id(value: Any) -> ObjectId:
    return ObjectId(str(value))


def _long(value: Any) -> Int64:
    return Int64(int(value))


def _decimal(value: Any) -> Decimal128:
    return Decimal128(str(value))


Constructor = Callable[[Any], Any]
DATE_CONSTRUCTORS = ("Date", "ISODate")
CONSTRUCTORS: dict[str, Constructor] = {
    "Date": date_from,
    "ISODate": date_from,
    "ObjectId": _object_id,
    "ObjectID": _object_id,
    "NumberInt": int,
    "Int32": int,
    "NumberLong": _long,
    "Long": _long,
    "NumberDecimal": _decimal,
    "Decimal128": _decimal,
    "Double": float,
    "Number": lambda value: number_from(str(value).strip()),
    "String": str,
    "UUID": lambda value: uuid.UUID(str(value)),
    "RegExp": lambda value: regex_from(str(value)),
}
# The same values as "extended JSON" writes them: {"$oid": "..."}.
EXTENDED_JSON: dict[str, Constructor] = {
    "$date": date_from,
    "$oid": _object_id,
    "$numberInt": int,
    "$numberLong": _long,
    "$numberDecimal": _decimal,
    "$numberDouble": float,
}


def construct(name: str, arguments: list[Any], now: datetime) -> Any:
    """The value of a call such as ObjectId("...")."""
    if name in DATE_CONSTRUCTORS:
        if not arguments:
            return now
        arguments = arguments[:1]
    if name not in CONSTRUCTORS or len(arguments) != 1:
        raise ShellError(f"{name}(...) is not supported.")
    try:
        return CONSTRUCTORS[name](arguments[0])
    except INVALID_VALUE as e:
        raise ShellError(f"{name}(...) has an invalid value: {e}") from e


def from_extended_json(members: dict[str, Any]) -> Any:
    """The value that {"$date": "..."} and the like stand for. Any other object
    stays as it is."""
    if len(members) != 1:
        return members
    [(name, value)] = members.items()
    if name not in EXTENDED_JSON or isinstance(value, dict | list):
        return members
    try:
        return EXTENDED_JSON[name](value)
    except INVALID_VALUE as e:
        raise ShellError(f"{name} has an invalid value: {e}") from e
