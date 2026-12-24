"""Has the server cut long values, which the driver would read whole."""

from collections.abc import Sequence

from datalyst.connectors.postgres.result_columns import ResultColumn
from datalyst.core.rows import MAX_CELL_BYTES, MAX_CELL_CHARS

# Types by their fixed numbers in pg_type.
TEXT_TYPES = frozenset({25, 1042, 1043})  # text, char, varchar
BYTEA = 17
# Types whose values are never long: boolean, "char", name, the integers, oid, the
# floats, money, macaddr, inet, cidr, the dates and times, numeric and uuid.
SHORT_TYPES = frozenset(
    {16, 18, 19, 20, 21, 23, 26, 700, 701, 790, 829, 869, 650}
    | {1082, 1083, 1114, 1184, 1186, 1266, 1700, 2950}
)


def long_positions(columns: Sequence[ResultColumn]) -> list[int]:
    return [
        position
        for position, column in enumerate(columns)
        if column.type_number not in SHORT_TYPES
    ]


def cut_sql(
    query: str, columns: Sequence[ResultColumn], cut_positions: Sequence[int]
) -> str:
    """Each column at ``cut_positions`` is empty when its value is too long, and a
    further column then has the start of it (see ``put_back``)."""
    # Named this way as the query can have two columns of the same name.
    names = [f"c{position}" for position in range(len(columns))]
    values = list(names)
    starts = []
    for position in cut_positions:
        value = f"q.{names[position]}"
        type_number = columns[position].type_number
        has_length = type_number == BYTEA or type_number in TEXT_TYPES
        measured = value if has_length else f"{value}::text"
        fits = f"pg_catalog.octet_length({measured}) <= {MAX_CELL_BYTES}"
        start = (
            f"pg_catalog.substring({measured}, 1, {MAX_CELL_CHARS})"
            if type_number == BYTEA
            else f'pg_catalog."left"({measured}, {MAX_CELL_CHARS})'
        )
        values[position] = f"CASE WHEN {fits} THEN {value} END"
        starts.append(f"CASE WHEN NOT {fits} THEN {start} END")
    # OFFSET 0 keeps the server from working out each value several times.
    return (
        f"SELECT {', '.join([*values, *starts])} FROM (\n{query}\n) "
        f"AS q({', '.join(names)}) OFFSET 0"
    )
