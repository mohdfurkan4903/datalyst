from pathlib import Path

from datalyst.core.models import TableRef


def literal(text: Path | str) -> str:
    """What goes between the single quotes of a text in SQL."""
    return str(text).replace("'", "''")


def quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def identifier(table: TableRef) -> str:
    return f"{quote(table.schema_name)}.{quote(table.name)}"
