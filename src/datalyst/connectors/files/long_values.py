"""Has DuckDB cut long values, which Python would otherwise read whole."""

import re
from collections.abc import Sequence

from datalyst.core.rows import MAX_CELL_BYTES, MAX_CELL_CHARS

# Types whose values are never long.
SHORT_TYPES = re.compile(
    r"(BOOLEAN|U?(TINY|SMALL|BIG|HUGE)?INT(EGER)?|FLOAT|DOUBLE|DECIMAL\(.*\)|UUID"
    r"|DATE|TIME[^\[]*|INTERVAL)$"
)


def long_positions(types: Sequence[str]) -> list[int]:
    return [
        position
        for position, data_type in enumerate(types)
        if not SHORT_TYPES.match(data_type)
    ]


def cut_sql(
    query: str, types: Sequence[str], cut_positions: Sequence[int], limit: int
) -> str:
    """Each column at ``cut_positions`` is empty when its value is too long, and a
    further column then has the start of it (see ``put_back``)."""
    # Named this way as the query can have two columns of the same name.
    names = [f"c{position}" for position in range(len(types))]
    # Python has no months: "1 month 3 days" would become 33 days.
    values = [
        f"{name}::VARCHAR" if data_type == "INTERVAL" else name
        for name, data_type in zip(names, types, strict=True)
    ]
    starts = []
    for position in cut_positions:
        name = names[position]
        size, start = _size_and_start(name, types[position])
        values[position] = f"CASE WHEN {size} <= {MAX_CELL_BYTES} THEN {name} END"
        starts.append(f"CASE WHEN {size} > {MAX_CELL_BYTES} THEN {start} END")
    return (
        f"SELECT {', '.join([*values, *starts])} FROM (\n{query}\n) "
        f"AS q({', '.join(names)}) LIMIT {limit}"
    )


def _size_and_start(name: str, data_type: str) -> tuple[str, str]:
    """The SQL for the bytes a value takes, and for its first characters."""
    if data_type == "BLOB":
        return f"octet_length({name})", f"{name}[1:{MAX_CELL_CHARS}]"
    text = name if data_type == "VARCHAR" else f"{name}::VARCHAR"
    return f"strlen({text})", f'"left"({text}, {MAX_CELL_CHARS})'
