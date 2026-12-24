import re
from collections import defaultdict
from dataclasses import dataclass

from datalyst.catalog.named_tables.wording import is_distinctive
from datalyst.core.models import DataSchema

_ONE_WORD = re.compile(r"\w+")
_WORD_OR_PATH = re.compile(r"\w+(?:\.\w+)*")


@dataclass
class NameIndex:
    """All names of a schema in lower case, with the tables they belong to."""

    schema: DataSchema
    tables: dict[str, list[str]]
    columns: dict[str, list[str]]
    schemas: set[str]
    qualified_tables: set[str]
    distinctive: set[str]
    # Names that are neither one word nor a dotted path: looked for one by one.
    odd_tables: list[str]
    odd_columns: list[str]

    def knows(self, name: str) -> bool:
        return name in self.tables or name in self.columns or name in self.schemas


_latest: NameIndex | None = None


def name_index(schema: DataSchema) -> NameIndex:
    """Built once per schema: a question looks through many messages, and a big
    database has a hundred thousand columns."""
    global _latest
    index = _latest
    if index is None or index.schema is not schema:
        index = _latest = _build_index(schema)
    return index


def _build_index(schema: DataSchema) -> NameIndex:
    tables: dict[str, list[str]] = defaultdict(list)
    columns: dict[str, list[str]] = defaultdict(list)
    distinctive: set[str] = set()
    for table in schema.tables:
        tables[table.name.lower()].append(table.qualified_name)
        for column in table.columns:
            columns[column.name.lower()].append(table.qualified_name)
        names = [table.name, *(column.name for column in table.columns)]
        distinctive.update(name.lower() for name in names if is_distinctive(name))
    return NameIndex(
        schema=schema,
        tables=dict(tables),
        columns=dict(columns),
        schemas={table.schema_name.lower() for table in schema.tables},
        qualified_tables={table.qualified_name.lower() for table in schema.tables},
        distinctive=distinctive,
        odd_tables=[name for name in tables if not _ONE_WORD.fullmatch(name)],
        odd_columns=[name for name in columns if not _WORD_OR_PATH.fullmatch(name)],
    )
