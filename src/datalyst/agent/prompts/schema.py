from datalyst.agent.prompts.text import one_line
from datalyst.core.models import (
    Column,
    ColumnProfile,
    DataSchema,
    ForeignKey,
    SemanticType,
    Table,
)

JSON_KEYS_SHOWN = 8
DATE_LENGTH = len("2024-12-31")


def render_schema(schema: DataSchema) -> str:
    if not schema.tables:
        return "(no tables available)"
    return "\n\n".join(_render_table(table) for table in schema.tables)


def _render_table(table: Table) -> str:
    references = {key.column: key for key in table.foreign_keys}
    heading = _with_note(table.qualified_name, table.description)
    columns = [
        _render_column(
            column, column.name in table.primary_key, references.get(column.name)
        )
        for column in table.columns
    ]
    return "\n".join([heading, *columns])


def _render_column(
    column: Column, is_primary_key: bool, reference: ForeignKey | None
) -> str:
    text = f"  {column.name} {column.data_type}"
    if is_primary_key:
        text += " PK"
    if reference:
        text += f" -> {reference.references_table}.{reference.references_column}"
    if meaning := _render_meaning(column):
        text += f" [{meaning}]"
    if column.sample_values:
        text += f" (values: {_quote_values(column.sample_values)})"
    return _with_note(text, column.description)


def _render_meaning(column: Column) -> str | None:
    """What the data type doesn't tell about the values."""
    profile = column.profile
    if profile is None:
        return None
    if column.data_type.lower().startswith(("date", "timestamp")):
        return _date_range(profile)
    match profile.semantic_type:
        case SemanticType.DATE_TEXT:
            return _render_text_date(profile)
        case SemanticType.MONEY_CENTS:
            return "money in cents"
        case SemanticType.NUMERIC_TEXT:
            return "number stored as text"
        case SemanticType.JSON if profile.json_keys:
            return "json keys: " + ", ".join(profile.json_keys[:JSON_KEYS_SHOWN])
    return None


def _render_text_date(profile: ColumnProfile) -> str:
    label = f"text date {profile.format}" if profile.format else "text date"
    dates = _date_range(profile)
    return f"{label}, {dates}" if dates else label


def _date_range(profile: ColumnProfile) -> str | None:
    if profile.min_value is None or profile.max_value is None:
        return None
    return f"{profile.min_value[:DATE_LENGTH]}..{profile.max_value[:DATE_LENGTH]}"


def _quote_values(values: list[str]) -> str:
    return ", ".join("'" + value.replace("'", "''") + "'" for value in values)


def _with_note(text: str, note: str | None) -> str:
    return f"{text} -- {one_line(note)}" if note else text
