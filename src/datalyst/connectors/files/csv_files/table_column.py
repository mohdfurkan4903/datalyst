from dataclasses import dataclass

from datalyst.connectors.files.names import column_names
from datalyst.connectors.files.source_columns import SourceColumn
from datalyst.connectors.files.sql_text import quote


@dataclass
class TableColumn:
    """A column of the file, and how it will be in the table."""

    source_name: str
    data_type: str  # in the file
    name: str
    value: str  # the SQL for its values
    currency: str = ""


def table_columns(columns: list[SourceColumn]) -> list[TableColumn]:
    names = column_names([column.name for column in columns])
    return [
        TableColumn(column.name, column.data_type, name, quote(column.name))
        for column, name in zip(columns, names, strict=True)
    ]
