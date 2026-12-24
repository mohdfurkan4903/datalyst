from datalyst.core.models import TableRef


def schema_name(name: str) -> str:
    """The name as Oracle keeps it: upper case, unless it was given in mixed
    case, which only a quoted name can have."""
    return name.upper() if name == name.lower() else name


def quote(name: str) -> str:
    return '"' + name.replace('"', "") + '"'  # Oracle names can't contain quotes


def quoted_table(table: TableRef) -> str:
    return f"{quote(table.schema_name)}.{quote(table.name)}"
