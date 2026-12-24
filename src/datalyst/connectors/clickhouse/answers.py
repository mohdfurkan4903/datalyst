import ipaddress
import uuid
from collections.abc import Iterable, Iterator, Sequence
from typing import Any

from clickhouse_connect.driver import Client

from datalyst.connectors.clickhouse.limits import one_answer
from datalyst.core.rows import Taken, take_rows


def read_answer(
    client: Client,
    query: str,
    settings: dict[str, Any],
    *,
    max_rows: int | None = None,
    max_bytes: int | None = None,
) -> tuple[list[str], Taken]:
    """The names of the columns, and the rows. An answer without rows comes
    without names."""
    with (
        one_answer(max_bytes) as answer,
        client.query_row_block_stream(
            query, settings=settings, query_formats={"FixedString": "string"}
        ) as blocks,
    ):
        columns = list(blocks.source.column_names)
        rows = _plain_rows(blocks)
        if max_rows:
            taken = take_rows(answer.checked(rows), max_rows)
        else:
            taken = Taken(list(rows))
        answer.finish()
    return columns, taken


def _plain_rows(blocks: Iterable[Iterable[Sequence[Any]]]) -> Iterator[list]:
    for block in blocks:
        for row in block:
            yield [_plain_value(value) for value in row]


def _plain_value(value: Any) -> Any:
    if isinstance(value, uuid.UUID | ipaddress.IPv4Address | ipaddress.IPv6Address):
        return str(value)
    if isinstance(value, dict):  # Map, JSON and named Tuple columns
        return {str(key): _plain_value(inner) for key, inner in value.items()}
    if isinstance(value, list | tuple | set):
        return [_plain_value(inner) for inner in value]
    return value
