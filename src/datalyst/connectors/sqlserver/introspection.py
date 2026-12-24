import hashlib
from typing import Any, NamedTuple

from datalyst.core.models import (
    Column,
    ForeignKey,
    Table,
    TableFingerprint,
    TableKind,
    TableRef,
)

TABLE_KINDS = {"TABLE": TableKind.TABLE, "VIEW": TableKind.VIEW}

SIZED_TYPES = {"char", "varchar", "binary", "varbinary"}
UNICODE_TYPES = {"nchar", "nvarchar"}
SCALED_TYPES = {"decimal", "numeric"}
FRACTIONAL_TYPES = {"datetime2", "datetimeoffset", "time"}

Row = dict[str, Any]


class Catalog(NamedTuple):
    tables: list[Row]
    columns: list[Row]
    constraints: list[Row]


class TableRows(NamedTuple):
    """The rows of the catalog about one table."""

    table: Row
    columns: list[Row]
    primary_key: list[Row]
    foreign_keys: list[Row]


def build_tables(catalog: Catalog) -> list[Table]:
    return [
        Table(
            schema_name=rows.table["schema_name"],
            name=rows.table["table_name"],
            kind=TABLE_KINDS[rows.table["table_type"]],
            row_estimate=_row_estimate(rows.table),
            description=rows.table["table_comment"] or None,
            columns=[_column(row) for row in rows.columns],
            primary_key=[row["column_name"] for row in rows.primary_key],
            foreign_keys=[_foreign_key(row) for row in rows.foreign_keys],
        )
        for rows in _split_by_table(catalog)
    ]


def build_fingerprints(catalog: Catalog) -> list[TableFingerprint]:
    return [
        TableFingerprint(
            table=TableRef(
                schema_name=rows.table["schema_name"], name=rows.table["table_name"]
            ),
            kind=TABLE_KINDS[rows.table["table_type"]],
            fingerprint=_fingerprint(rows),
            row_estimate=_row_estimate(rows.table),
        )
        for rows in _split_by_table(catalog)
    ]


def column_type(column: Row) -> str:
    """The type as written in a CREATE TABLE: nvarchar(50), decimal(10,2)..."""
    name = str(column["type_name"])
    size = _type_size(name.lower(), column)
    return name if size is None else f"{name}({size})"


def _type_size(type_name: str, column: Row) -> str | None:
    """What stands between the brackets, for a type that has them."""
    if type_name in SIZED_TYPES | UNICODE_TYPES and column["max_length"] == -1:
        return "max"
    if type_name in SIZED_TYPES:
        return str(column["max_length"])
    if type_name in UNICODE_TYPES:
        return str(column["max_length"] // 2)  # two bytes a character
    if type_name in SCALED_TYPES:
        return f"{column['precision']},{column['scale']}"
    if type_name in FRACTIONAL_TYPES:
        return str(column["scale"])
    return None


def _split_by_table(catalog: Catalog) -> list[TableRows]:
    found = {
        _table_key(row): TableRows(row, columns=[], primary_key=[], foreign_keys=[])
        for row in catalog.tables
    }
    # A table made between two of the queries has columns or keys but isn't found.
    for row in catalog.columns:
        rows = found.get(_table_key(row))
        if rows is not None:
            rows.columns.append(row)
    for row in catalog.constraints:
        rows = found.get(_table_key(row))
        if rows is None:
            continue
        if row["kind"] == "PRIMARY KEY":
            rows.primary_key.append(row)
        else:
            rows.foreign_keys.append(row)
    return list(found.values())


def _table_key(row: Row) -> tuple[str, str]:
    return row["schema_name"], row["table_name"]


def _column(row: Row) -> Column:
    return Column(
        name=row["column_name"],
        data_type=column_type(row),
        nullable=bool(row["is_nullable"]),
        description=row["column_comment"] or None,
    )


def _foreign_key(row: Row) -> ForeignKey:
    return ForeignKey(
        column=row["column_name"],
        references_table=f"{row['ref_schema']}.{row['ref_table']}",
        references_column=row["ref_column"],
    )


def _row_estimate(row: Row) -> int | None:
    if row["table_type"] != "TABLE" or row["row_estimate"] is None:
        return None
    return int(row["row_estimate"])


def _fingerprint(rows: TableRows) -> str:
    # WARNING: when this text changes, every table counts as changed.
    constraints = [*rows.primary_key, *rows.foreign_keys]
    parts = [
        rows.table["table_comment"] or "",
        ",".join(_column_text(row) for row in rows.columns),
        ",".join(sorted(_constraint_text(row) for row in constraints)),
    ]
    return hashlib.md5("|".join(parts).encode()).hexdigest()


def _column_text(row: Row) -> str:
    nullable = "YES" if row["is_nullable"] else "NO"
    comment = row["column_comment"] or ""
    return ":".join([row["column_name"], column_type(row), nullable, comment])


def _constraint_text(row: Row) -> str:
    fields = ("kind", "column_name", "ref_schema", "ref_table", "ref_column")
    return ":".join(str(row[field]) for field in fields)
