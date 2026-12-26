from typing import Any

from datalyst.core.models import Column, ForeignKey, Table

MOST_EXAMPLE_VALUES = 10


def mentions(table: Table, words: list[str]) -> bool:
    """Whether the names, descriptions or synonyms of the table or its columns
    have all these lowercase words, in any place: "customer email"."""
    searched = [table.qualified_name, table.description or "", *table.synonyms]
    for column in table.columns:
        searched += [column.name, column.description or "", *column.synonyms]
    text = "\n".join(searched).lower()
    return all(word in text for word in words)


def describe_table(table: Table, with_example_values: bool) -> dict[str, Any]:
    foreign_keys = {key.column: key for key in table.foreign_keys}
    described: dict[str, Any] = {
        "name": table.qualified_name,
        "kind": table.kind.value,
        "columns": [
            _describe_column(
                column,
                is_primary_key=column.name in table.primary_key,
                foreign_key=foreign_keys.get(column.name),
                with_example_values=with_example_values,
            )
            for column in table.columns
        ],
    }
    if table.description:
        described["description"] = table.description
    if table.row_estimate is not None:
        described["row_estimate"] = table.row_estimate
    return described


def _describe_column(
    column: Column,
    is_primary_key: bool,
    foreign_key: ForeignKey | None,
    with_example_values: bool,
) -> dict[str, Any]:
    described: dict[str, Any] = {"name": column.name, "type": column.data_type}
    if is_primary_key:
        described["primary_key"] = True
    if foreign_key:
        described["references"] = (
            f"{foreign_key.references_table}.{foreign_key.references_column}"
        )
    if column.description:
        described["description"] = column.description
    if with_example_values and column.sample_values:
        described["example_values"] = column.sample_values[:MOST_EXAMPLE_VALUES]
    return described
