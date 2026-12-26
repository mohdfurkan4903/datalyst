from collections import defaultdict
from collections.abc import Mapping

from datalyst.core.models import Column, ColumnRef, DataSchema, Table


class KnownNames:
    """Finds what a name stands for: as it is written, or else in other capitals or
    without its schema, if only one thing can be meant."""

    def __init__(self, schema: DataSchema) -> None:
        self._tables: dict[str, Table] = {}
        self._columns: dict[str, ColumnRef] = {}
        self._similar_tables: dict[str, list[Table]] = defaultdict(list)
        self._similar_columns: dict[str, list[ColumnRef]] = defaultdict(list)
        for table in schema.tables:
            self._tables[table.qualified_name] = table
            for name in (table.qualified_name, table.name):
                self._similar_tables[name.casefold()].append(table)
            for column in table.columns:
                self._add_column(table, column)

    def _add_column(self, table: Table, column: Column) -> None:
        ref = ColumnRef(table=table.ref, column=column.name)
        self._columns[ref.qualified_name] = ref
        for table_name in (table.qualified_name, table.name):
            name = f"{table_name}.{column.name}"
            self._similar_columns[name.casefold()].append(ref)

    def table(self, name: str) -> Table | None:
        return self._tables.get(name) or _only_one(self._similar_tables, name)

    def column(self, name: str) -> ColumnRef | None:
        """By a name that includes its table, such as public.orders.id."""
        return self._columns.get(name) or _only_one(self._similar_columns, name)


def column_of(table: Table, name: str) -> Column | None:
    for column in table.columns:
        if column.name == name:
            return column
    similar = [c for c in table.columns if c.name.casefold() == name.casefold()]
    return similar[0] if len(similar) == 1 else None


def _only_one[Named](found: Mapping[str, list[Named]], name: str) -> Named | None:
    similar = found.get(name.casefold(), [])
    return similar[0] if len(similar) == 1 else None
