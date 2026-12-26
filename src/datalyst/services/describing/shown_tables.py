"""What the model gets to see of a source: names, types, links and descriptions.
Never values, whatever the source's policy."""

from collections.abc import Sequence

from datalyst.catalog.search import BM25TableSearch
from datalyst.core.models import Column, DataSchema, GlossaryTerm, Table

# About 12,000 tokens. Beyond it only the names of tables are given, and first of
# those the words don't seem to be about.
MOST_CHARACTERS = 40_000
MOST_CHARACTERS_OF_NAMES = 10_000


def show_source(
    name: str, schema: DataSchema, terms: Sequence[GlossaryTerm], words: str
) -> str:
    in_full, only_names = _tables_to_show(schema, words)
    parts = [f"Data source: {name}"]
    if schema.description:
        parts.append(f"Description: {_on_one_line(schema.description)}")
    if terms:
        parts.append("\n".join(["Business terms:", *map(_show_term, terms)]))
    parts += in_full
    if only_names:
        parts.append(f"Other tables: {', '.join(only_names)}")
    return "\n\n".join(parts)


def _tables_to_show(schema: DataSchema, words: str) -> tuple[list[str], list[str]]:
    """The tables in full, and the names of those there is no room for."""
    shown: dict[str, str] = {}
    room = MOST_CHARACTERS
    for table in _likeliest_first(schema, words):
        text = _show_table(table)
        if len(text) <= room or not shown:
            shown[table.qualified_name] = text
            room -= len(text)
    names = [table.qualified_name for table in schema.tables]
    in_full = [shown[name] for name in names if name in shown]
    return in_full, _that_fit([name for name in names if name not in shown])


def _likeliest_first(schema: DataSchema, words: str) -> list[Table]:
    scores = BM25TableSearch(schema).scores([words])
    places = sorted(
        range(len(schema.tables)), key=lambda place: scores.get(place, 0), reverse=True
    )
    return [schema.tables[place] for place in places]


def _that_fit(names: list[str]) -> list[str]:
    fitting = []
    room = MOST_CHARACTERS_OF_NAMES
    for name in names:
        room -= len(name)
        if room < 0:
            break
        fitting.append(name)
    return fitting


def _show_table(table: Table) -> str:
    targets = {
        key.column: f"{key.references_table}.{key.references_column}"
        for key in table.foreign_keys
    }
    heading = f"Table {table.qualified_name}{_note(table.description)}"
    columns = [_show_column(each, targets.get(each.name)) for each in table.columns]
    return "\n".join([heading, *columns])


def _show_column(column: Column, target: str | None) -> str:
    link = f" -> {target}" if target else ""
    return f"  {column.name} {column.data_type}{link}{_note(column.description)}"


def _show_term(term: GlossaryTerm) -> str:
    return f"- {term.term}: {_on_one_line(term.definition)}"


def _note(description: str | None) -> str:
    return f" -- {_on_one_line(description)}" if description else ""


def _on_one_line(text: str) -> str:
    return " ".join(text.split())
