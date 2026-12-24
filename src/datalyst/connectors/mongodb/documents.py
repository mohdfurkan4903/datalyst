import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from bson import Binary, Code, Decimal128, Int64, ObjectId, Regex, Timestamp
from bson.raw_bson import RawBSONDocument

from datalyst.core.rows import Taken, take_rows


def take_documents(found: Iterator[dict], limit: int) -> tuple[list[dict], Taken]:
    """``take_rows`` for documents, whose fields differ."""
    names: list[list[str]] = []

    def values() -> Iterator[list]:
        for document in found:
            names.append(list(document))
            yield list(document.values())

    taken = take_rows(values(), limit)
    kept = zip(names, taken.rows, strict=False)
    return [dict(zip(n, row, strict=True)) for n, row in kept], taken


def documents_as_table(documents: list[dict]) -> tuple[list[str], list[list]]:
    """Documents as rows. A grouping by several fields gives them as one _id
    object; each becomes a column of its own."""
    flat = []
    for document in documents:
        key = document.get("_id")
        if isinstance(key, dict) and not key.keys() & (document.keys() - {"_id"}):
            document = {**key, **{k: v for k, v in document.items() if k != "_id"}}
        flat.append(document)
    columns = list(dict.fromkeys(name for one in flat for name in one))
    return columns, [[plain_value(one.get(name)) for name in columns] for one in flat]


def unpack_raw(value: Any) -> Any:
    if isinstance(value, RawBSONDocument):
        return {k: unpack_raw(v) for k, v in value.items()}
    if isinstance(value, list):
        return [unpack_raw(v) for v in value]
    return value


def plain_value(value: Any) -> Any:
    if value is None or isinstance(value, bool | str | float | datetime):
        return value
    if isinstance(value, Int64):
        return int(value)
    if isinstance(value, Decimal128):
        return value.to_decimal()
    if isinstance(value, dict):
        return {str(k): plain_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [plain_value(v) for v in value]
    if isinstance(value, Timestamp):
        return value.as_datetime().astimezone(UTC).replace(tzinfo=None)
    if isinstance(value, Regex):
        return f"/{value.pattern}/"
    if isinstance(value, Binary) and value.subtype in (3, 4):
        return str(uuid.UUID(bytes=bytes(value)))
    if isinstance(value, bytes):
        return bytes(value)
    if isinstance(value, int):
        return value
    return str(value) if isinstance(value, ObjectId | uuid.UUID | Code) else repr(value)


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
