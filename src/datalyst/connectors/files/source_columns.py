from typing import NamedTuple

import duckdb


class SourceColumn(NamedTuple):
    """A column as DuckDB finds it in a file."""

    name: str
    data_type: str


def describe_columns(
    db: duckdb.DuckDBPyConnection, relation: str
) -> list[SourceColumn]:
    described = db.execute(f"DESCRIBE SELECT * FROM {relation}").fetchall()
    return [SourceColumn(name, str(data_type)) for name, data_type, *_ in described]
