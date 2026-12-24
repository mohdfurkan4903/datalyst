import hashlib
import json
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path

from datalyst.connectors.files.sql_text import identifier, literal
from datalyst.connectors.files.table_files import ABOUT_KEY
from datalyst.connectors.files.tables_database import TablesDatabase
from datalyst.core.models import Column, Table, TableFingerprint, TableKind, TableRef

SCHEMA = "main"

COLUMNS_SQL = """
SELECT table_name, column_name, data_type, is_nullable
FROM information_schema.columns
WHERE table_schema = 'main'
ORDER BY table_name, ordinal_position
"""


def read_fingerprints(database: TablesDatabase) -> list[TableFingerprint]:
    database.refresh()
    columns = _read_columns(database)
    return [
        TableFingerprint(
            table=TableRef(schema_name=SCHEMA, name=name),
            kind=TableKind.TABLE,
            fingerprint=_fingerprint(path, columns[name]),
            row_estimate=_count_rows(database, name),
        )
        for name, path in sorted(database.tables.items())
    ]


def read_tables(
    database: TablesDatabase, wanted: Sequence[TableRef] | None
) -> list[Table]:
    """All tables if none are named."""
    database.refresh()
    columns = _read_columns(database)
    names = sorted(database.tables)
    if wanted is not None:
        wanted_names = {table.name for table in wanted}
        names = [name for name in names if name in wanted_names]
    return [_read_table(database, name, columns[name]) for name in names]


def _read_table(database: TablesDatabase, name: str, columns: list[Column]) -> Table:
    about = _read_about(database, name)
    descriptions = about.get("columns", {})
    return Table(
        schema_name=SCHEMA,
        name=name,
        description=about.get("table") or None,
        row_estimate=_count_rows(database, name),
        columns=[
            column.model_copy(update={"description": descriptions.get(column.name)})
            for column in columns
        ],
    )


def _read_about(database: TablesDatabase, name: str) -> dict:
    """What was known when the file was read: its heading, unit and currency.
    Files from before this was kept, or made elsewhere, have nothing."""
    path = literal(database.tables[name])
    found = database.read(
        f"SELECT decode(value) FROM parquet_kv_metadata('{path}') "
        f"WHERE decode(key) = '{ABOUT_KEY}'",
        f"describe {name}",
    )
    return json.loads(found[0][0]) if found else {}


def _read_columns(database: TablesDatabase) -> defaultdict[str, list[Column]]:
    """The columns of each table."""
    columns = defaultdict(list)
    for table, name, data_type, nullable in database.read(
        COLUMNS_SQL, "read the columns"
    ):
        columns[table].append(
            Column(name=name, data_type=data_type, nullable=nullable == "YES")
        )
    return columns


def _count_rows(database: TablesDatabase, name: str) -> int:
    table = identifier(TableRef(schema_name=SCHEMA, name=name))
    return database.read(f"SELECT COUNT(*) FROM {table}", f"count {name}")[0][0]


def _fingerprint(path: Path, columns: list[Column]) -> str:
    """Changes when the table does."""
    stat = path.stat()
    listed = ",".join(f"{column.name}:{column.data_type}" for column in columns)
    text = f"{listed}|{stat.st_size}|{stat.st_mtime_ns}"
    return hashlib.md5(text.encode()).hexdigest()
