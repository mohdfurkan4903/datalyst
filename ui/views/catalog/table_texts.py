from ui.design import count

KIND_NAMES = {"view": "View", "materialized_view": "View"}  # a table needs no word


def full_name(table: dict) -> str:
    return f"{table['schema_name']}.{table['name']}"


def about_table(table: dict) -> str:
    """Its kind and size, in a few words."""
    parts = [count(len(table["columns"]), "column")]
    if table["kind"] in KIND_NAMES:
        parts.insert(0, KIND_NAMES[table["kind"]])
    if table.get("row_estimate") is not None:
        parts.append(f"about {count(table['row_estimate'], 'row')}")
    return " · ".join(parts)


def description_in_use(table_or_column: dict) -> str | None:
    """As the AI model gets it: a person's own words, then the database's, then AI's."""
    if is_described_by_person(table_or_column):
        return table_or_column["description"]
    return table_or_column.get("comment") or table_or_column.get("description")


def is_described_by_person(table_or_column: dict) -> bool:
    return table_or_column.get("description_origin") == "human"
