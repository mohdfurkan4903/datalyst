"""A table while it is corrected: what the server found, and besides

- ``found_as``: its name before any correction
- ``wanted``: whether to add it
- ``base``: the values the grid starts from
- ``version``: goes up when the grid has to start from another ``base``
- ``edited`` and ``titles``: the values and the column names as corrected on screen;
  ``settle`` moves them into ``base`` and ``columns``
"""

import pandas as pd


def editable_table(found: dict) -> dict:
    return {
        **found,
        "found_as": found["name"],
        "wanted": True,
        "version": 0,
        "base": pd.DataFrame(found["rows"], columns=column_ids(found), dtype=str),
    }


def column_ids(table: dict) -> list[str]:
    """The grid knows its columns by number: names can change, or be the same."""
    return [str(index) for index in range(len(table["columns"]))]


def restart_grid(table: dict) -> None:
    """Have the grid start afresh, from the values as corrected so far."""
    table["base"] = table.pop("edited").reset_index(drop=True)
    table["version"] += 1


def settle(table: dict) -> None:
    """Keep the corrections made to a table that is no longer on screen."""
    if "edited" in table:
        restart_grid(table)
        table["columns"] = table.pop("titles")


def approved_table(table: dict) -> dict:
    """The table as it is sent to the server."""
    values = table.get("edited", table["base"])
    return {
        "name": table["name"],
        "columns": table.get("titles", table["columns"]),
        "rows": [
            ["" if pd.isna(value) else str(value) for value in row]
            for row in values.itertuples(index=False, name=None)
        ],
        "about": table["about"],
    }
