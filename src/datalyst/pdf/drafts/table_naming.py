from collections.abc import Collection
from pathlib import Path

from datalyst.connectors.files.importer import table_name
from datalyst.pdf.drafts.open_table import OpenTable
from datalyst.pdf.layout.patterns import AMOUNT_UNIT

LONGEST_NAME_BEFORE_NUMBER = 58


def name_table(
    table: OpenTable, filename: str, is_only_table: bool, taken: Collection[str]
) -> str:
    stem = Path(filename).stem
    if is_only_table:
        name = table_name(f"{stem}.pdf")
    elif table.grid.title:
        name = table_name(f"{table.grid.title}.pdf")
    else:
        name = table_name(f"{stem} page {table.pages[0]}.pdf")

    unique_name, number = name, 1
    while unique_name in taken:
        number += 1
        unique_name = f"{name[:LONGEST_NAME_BEFORE_NUMBER]}_{number}"
    return unique_name


def describe_table(table: OpenTable, filename: str) -> str:
    """What the file says about the table. It is kept for the AI model to read."""
    first, last = table.pages[0], table.pages[-1]
    where = f"page {first}" if len(table.pages) == 1 else f"pages {first}-{last}"
    title = f"{table.grid.title}. " if table.grid.title else ""
    unit = table.grid.amount_unit or next(
        (name for name in table.columns if AMOUNT_UNIT.search(name)), ""
    )
    amounts = f" Amounts: {unit}." if unit else ""
    return f"{title}From {filename}, {where}.{amounts}"
