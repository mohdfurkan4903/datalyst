from collections.abc import Sequence
from decimal import Decimal
from typing import Any, NamedTuple

import oracledb

from datalyst.connectors.oracle.long_values import (
    LONG_ROWS_AT_A_TIME,
    cut_sql,
    has_long_type,
    has_zones,
    lob_positions,
)
from datalyst.connectors.oracle.values import plain_value
from datalyst.core.rows import Taken, put_back, take_rows

MAX_ROWS_AT_A_TIME = 1000

Parameters = dict[str, Any]


class Answer(NamedTuple):
    columns: list[str]
    taken: Taken

    def as_dicts(self) -> list[dict[str, Any]]:
        names = [column.lower() for column in self.columns]
        return [dict(zip(names, row, strict=True)) for row in self.taken.rows]


def run_query(
    cursor: oracledb.Cursor,
    query: str,
    parameters: Parameters | None = None,
    limit: int | None = None,
) -> Answer:
    """All rows without a ``limit``."""
    cursor.arraysize = _rows_at_a_time(limit)
    _execute(cursor, query, parameters)
    return _read_answer(cursor, cursor.description or [], limit)


def run_query_cutting_long_values(
    cursor: oracledb.Cursor, query: str, limit: int
) -> Answer:
    """Has the server cut long values, which the driver would read whole."""
    cursor.arraysize = _rows_at_a_time(limit)
    # After parse, the driver no longer looks at fetch_decimals.
    cursor.outputtypehandler = _numbers_as_decimals
    cursor.parse(query)
    columns = cursor.description or []
    if has_long_type(columns):
        cursor.arraysize = min(cursor.arraysize, LONG_ROWS_AT_A_TIME)
    cut_positions = lob_positions(columns)
    if cut_positions or has_zones(columns):
        query = cut_sql(query, columns, cut_positions)
    _execute(cursor, query)
    return _read_answer(cursor, columns, limit, cut_positions)


def _numbers_as_decimals(
    cursor: oracledb.Cursor, column: oracledb.FetchInfo
) -> oracledb.Var | None:
    if column.type_code is oracledb.DB_TYPE_NUMBER:
        return cursor.var(Decimal, arraysize=cursor.arraysize)
    return None


def _rows_at_a_time(limit: int | None) -> int:
    if not limit:
        return MAX_ROWS_AT_A_TIME
    # One more, to see whether there is more without another round trip.
    return min(limit + 1, MAX_ROWS_AT_A_TIME)


def _execute(
    cursor: oracledb.Cursor, query: str, parameters: Parameters | None = None
) -> None:
    cursor.prefetchrows = cursor.arraysize + 1
    # LOBs as plain text and bytes; numbers without losing digits.
    cursor.execute(query, parameters, fetch_lobs=False, fetch_decimals=True)


def _read_answer(
    cursor: oracledb.Cursor,
    columns: Sequence[oracledb.FetchInfo],
    limit: int | None,
    cut_positions: Sequence[int] = (),
) -> Answer:
    if limit:
        taken = take_rows(put_back(cursor, cut_positions, len(columns)), limit)
    else:
        taken = Taken(cursor.fetchall())
    rows = _plain_rows(taken.rows, columns)
    return Answer([column.name for column in columns], taken._replace(rows=rows))


def _plain_rows(
    rows: Sequence[Sequence[Any]], columns: Sequence[oracledb.FetchInfo]
) -> list[list]:
    whole_numbers = [_has_no_decimals(column) for column in columns]
    return [
        [
            plain_value(value, whole_number=whole_number)
            for value, whole_number in zip(row, whole_numbers, strict=True)
        ]
        for row in rows
    ]


def _has_no_decimals(column: oracledb.FetchInfo) -> bool:
    if column.type_code is not oracledb.DB_TYPE_NUMBER:
        return False
    return not (column.scale and column.scale > 0)
