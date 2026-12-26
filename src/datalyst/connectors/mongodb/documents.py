import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from bson import Binary, Decimal128, ObjectId, Regex, Timestamp
from bson.binary import OLD_UUID_SUBTYPE, UUID_SUBTYPE
from bson.datetime_ms import DatetimeMS
from bson.raw_bson import RawBSONDocument

from datalyst.core.rows import Taken, take_rows

UUID_SUBTYPES = (OLD_UUID_SUBTYPE, UUID_SUBTYPE)


def take_documents(found: Iterator[dict], limit: int) -> tuple[list[dict], Taken]:
    """``take_rows`` for documents, whose fields differ."""
    names_by_document: list[list[str]] = []

    def rows_of_values() -> Iterator[list]:
        for document in found:
            names_by_document.append(list(document))
            yield list(document.values())

    taken = take_rows(rows_of_values(), limit)
    # Without strict: one more document than was taken may have been looked at.
    documents = [
        dict(zip(names, values, strict=True))
        for names, values in zip(names_by_document, taken.rows, strict=False)
    ]
    return documents, taken


def documents_as_table(documents: list[dict]) -> tuple[list[str], list[list]]:
    flat_documents = [_with_group_as_fields(document) for document in documents]
    columns = list(
        dict.fromkeys(name for document in flat_documents for name in document)
    )
    rows = [
        [plain_value(document.get(name)) for name in columns]
        for document in flat_documents
    ]
    return columns, rows


def _with_group_as_fields(document: dict) -> dict:
    """A grouping by several fields gives them as one _id object. Each becomes a field
    of its own, unless another one has its name."""
    group = document.get("_id")
    if not isinstance(group, dict):
        return document
    others = {name: value for name, value in document.items() if name != "_id"}
    if group.keys() & others.keys():
        return document
    return {**group, **others}


def unpack_raw(value: Any) -> Any:
    if isinstance(value, RawBSONDocument):
        return {name: unpack_raw(inner) for name, inner in value.items()}
    if isinstance(value, list):
        return [unpack_raw(item) for item in value]
    return value


def plain_value(value: Any) -> Any:
    """A MongoDB value as one that Python has itself."""
    if value is None or isinstance(value, bool | str | float | datetime):
        return value
    if isinstance(value, int):
        return int(value)  # MongoDB has a type of its own for long ones
    if isinstance(value, dict):
        return {str(name): plain_value(inner) for name, inner in value.items()}
    if isinstance(value, list):
        return [plain_value(item) for item in value]
    if isinstance(value, bytes):
        return _plain_bytes(value)
    if isinstance(value, Decimal128):
        return value.to_decimal()
    if isinstance(value, DatetimeMS):  # outside the years 1 to 9999
        return f"{int(value)} ms after 1970"
    if isinstance(value, Timestamp):
        return value.as_datetime().astimezone(UTC).replace(tzinfo=None)
    if isinstance(value, Regex):
        return f"/{value.pattern}/"
    if isinstance(value, ObjectId | uuid.UUID):
        return str(value)
    return repr(value)


def _plain_bytes(value: bytes) -> bytes | str:
    is_uuid = isinstance(value, Binary) and value.subtype in UUID_SUBTYPES
    return str(uuid.UUID(bytes=bytes(value))) if is_uuid else bytes(value)


def value_as_text(value: Any) -> str:
    plain = plain_value(value)
    if isinstance(plain, bool):
        return str(plain).lower()
    return plain.isoformat() if isinstance(plain, datetime) else str(plain)


def at_path(value: Any, path: str) -> Any:
    """The value at a dotted path; inside a list, that of the first item with one."""
    for name in path.split("."):
        while isinstance(value, list):
            value = next(
                (item for item in value if isinstance(item, dict) and name in item),
                None,
            )
        if not isinstance(value, dict):
            return None
        value = value.get(name)
    return value
