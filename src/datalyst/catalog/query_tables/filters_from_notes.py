"""Finds a filter the model took from a note, though the question asks for something else.

A note says "only paid orders count as revenue". The model then likes to count only the
paid orders too, when the question is how many orders there are.
"""

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from datalyst.catalog.query_tables.counts_beside_totals import (
    counts_beside_totals,
    filters_read_by,
)
from datalyst.catalog.query_tables.earlier_figures import has_filter_of_earlier_figure
from datalyst.catalog.query_tables.references import MONGODB
from datalyst.catalog.query_tables.resolving import DEFAULT_SCHEMA, tables_in_sql
from datalyst.core.models import DataSchema, GlossaryTerm, Table, VerifiedQuery

_SHORTEST_WORD = 4
# Words that say nothing about which figure a note or a question is about.
_COMMON_WORDS = frozenset(
    [
        "average",
        "calculated",
        "count",
        "counted",
        "each",
        "from",
        "have",
        "many",
        "much",
        "number",
        "only",
        "that",
        "these",
        "this",
        "total",
        "what",
        "when",
        "where",
        "which",
        "with",
    ]
)
# A note with one of these is about every figure: "never count test orders".
_ABOUT_EVERYTHING = frozenset(
    ["always", "exclude", "excluded", "ignore", "ignored", "never", "test", "tests"]
)


@dataclass(frozen=True)
class Asked:
    """Everything that can ask for a filter."""

    by_user: str  # the question, and what the user said about how to answer
    terms: Sequence[GlossaryTerm] = ()
    examples: Sequence[VerifiedQuery] = ()
    earlier: Sequence[str] = ()  # the queries of this chat


def filter_from_note(
    sql: str,
    asked: Asked,
    schema: DataSchema,
    dialect: str = "postgres",
    default_schema: str = DEFAULT_SCHEMA,
) -> str | None:
    """Which filter has its values from a note on a figure that wasn't asked for, or not
    alone: then the filter also changes the counts beside that figure."""
    if dialect == MONGODB:
        return None
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
    except (SqlglotError, RecursionError):
        return None
    names = tables_in_sql(sql, schema, dialect, default_schema)
    tables = [table for table in schema.tables if table.qualified_name in names]
    definitions = [f"{term.term}: {term.definition}" for term in asked.terms]
    by_user_or_example = _words(asked.by_user) | _words(
        " ".join(example.sql for example in asked.examples)
    )
    known = by_user_or_example | _words(" ".join(definitions))
    names_rows = bool(_words(asked.by_user) & _names_of(tables))
    counts = counts_beside_totals(tree)
    figures = _not_counted(definitions, counts)
    of_counts = {part for count in counts for part in filters_read_by(count, tree)}
    for comparison in _filters(tree):
        values = _values(comparison)
        note = _note_with_values(comparison, tables)
        is_of_another_figure = note and not (_words(note) - _names_of(tables)) & known
        if not is_of_another_figure:
            changes_a_count = id(comparison.find_ancestor(exp.Where, exp.Join)) in (
                of_counts
            )
            if not changes_a_count or _words(" ".join(values)) & by_user_or_example:
                continue
            note = note or _first_with(values, figures)
        if note and not has_filter_of_earlier_figure(
            tree, values, asked.earlier, dialect, names_rows=names_rows
        ):
            is_negated = isinstance(comparison.parent, exp.Not)
            shown = comparison.parent if is_negated else comparison
            return f'{shown.sql(dialect=dialect)} comes from this note: "{note}"'
    return None


def _filters(tree: exp.Expression) -> Iterator[exp.Expression]:
    """Comparisons of a column with fixed values that decide which rows are read, not
    those that belong to one figure, as in SUM(CASE WHEN ...)."""
    conditions = [where.this for where in tree.find_all(exp.Where)]
    conditions += [join.args.get("on") for join in tree.find_all(exp.Join)]
    for condition in filter(None, conditions):
        if isinstance(condition.parent.parent, exp.Filter):
            continue
        for found in condition.find_all(exp.EQ, exp.NEQ, exp.In):
            if found.find(exp.Column) and not found.find(exp.Query):
                yield found


def _note_with_values(comparison: exp.Expression, tables: list[Table]) -> str | None:
    """The note on the column or its table that has one of the values in it."""
    column = comparison.find(exp.Column).name.lower()
    values = _values(comparison)
    for table in tables:
        for known in table.columns:
            if known.name.lower() != column:
                continue
            for note in filter(None, (known.description, table.description)):
                if _is_about_everything(note):
                    return None
                if found := _first_with(values, [note]):
                    return found
    return None


def _values(comparison: exp.Expression) -> list[str]:
    return [value.name for value in comparison.find_all(exp.Literal, exp.National)]


def _not_counted(definitions: list[str], counts: list[exp.Count]) -> list[str]:
    """Without the definition of what is counted, such as buyers."""
    names = [count.parent.alias for count in counts if count.parent]
    counted = _words(" ".join(names).replace("_", " "))
    return [each for each in definitions if not _words(each.split(":")[0]) & counted]


def _is_about_everything(note: str) -> bool:
    return not _ABOUT_EVERYTHING.isdisjoint(re.findall(r"\w+", note.lower()))


def _first_with(values: list[str], notes: list[str]) -> str | None:
    """The first note that has one of the values in it."""
    for note in notes:
        if any(_is_in(note, value) for value in values):
            return " ".join(note.split())
    return None


def _is_in(note: str, value: str) -> bool:
    if not value:
        return False
    is_code = len(value) < _SHORTEST_WORD  # the code A is not the word "a"
    capitals = re.NOFLAG if is_code else re.IGNORECASE
    return re.search(rf"\b{re.escape(value)}\b", note, capitals) is not None


def _names_of(tables: list[Table]) -> set[str]:
    return {word for table in tables for word in _words(table.name.replace("_", " "))}


def _words(text: str) -> set[str]:
    words = re.findall(r"\w+", text.lower())
    return {
        word.removesuffix("s")
        for word in words
        if len(word) >= _SHORTEST_WORD and word not in _COMMON_WORDS
    }
