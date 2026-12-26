"""Has the server cut long values, which the driver would read whole."""

from collections.abc import Sequence

import oracledb

from datalyst.core.rows import MAX_CELL_CHARS

LOB_TYPES = (oracledb.DB_TYPE_CLOB, oracledb.DB_TYPE_NCLOB, oracledb.DB_TYPE_BLOB)
# Types whose values can be long: the driver holds this many rows of them at a time.
LONG_TYPES = (
    *LOB_TYPES,
    oracledb.DB_TYPE_JSON,
    oracledb.DB_TYPE_LONG,
    oracledb.DB_TYPE_LONG_RAW,
    oracledb.DB_TYPE_XMLTYPE,
)
LONG_ROWS_AT_A_TIME = 50
BLOB_START_BYTES = 2000  # as much as a query can give of one


def lob_positions(columns: Sequence[oracledb.FetchInfo]) -> list[int]:
    return [i for i, column in enumerate(columns) if column.type_code in LOB_TYPES]


def has_long_type(columns: Sequence[oracledb.FetchInfo]) -> bool:
    return any(column.type_code in LONG_TYPES for column in columns)


def has_zones(columns: Sequence[oracledb.FetchInfo]) -> bool:
    return any(c.type_code is oracledb.DB_TYPE_TIMESTAMP_TZ for c in columns)


def cut_sql(
    query: str, columns: Sequence[oracledb.FetchInfo], cut_positions: Sequence[int]
) -> str:
    """Each column at ``cut_positions`` is empty when its value is too long, and a
    further column then has the start of it (see ``put_back``). Times with a zone come
    without it."""
    # Named this way as the query can have two columns of the same name.
    names = [f"c{i}" for i in range(len(columns))]
    # The driver can't read a zone's name, and leaves out an offset.
    values = [
        f"CAST({name} AS TIMESTAMP)"
        if column.type_code is oracledb.DB_TYPE_TIMESTAMP_TZ
        else name
        for name, column in zip(names, columns, strict=True)
    ]
    starts = []
    for i in cut_positions:
        size = f"SYS.DBMS_LOB.GETLENGTH({names[i]})"
        values[i] = f"CASE WHEN {size} <= {MAX_CELL_CHARS} THEN {names[i]} END"
        start = (
            f"SYS.DBMS_LOB.SUBSTR({names[i]}, {BLOB_START_BYTES}, 1)"
            if columns[i].type_code is oracledb.DB_TYPE_BLOB
            else f"SUBSTR({names[i]}, 1, {MAX_CELL_CHARS})"
        )
        starts.append(f"CASE WHEN {size} > {MAX_CELL_CHARS} THEN {start} END")
    return (
        f"WITH q ({', '.join(names)}) AS (\n{query}\n) "
        f"SELECT {', '.join([*values, *starts])} FROM q"
    )
