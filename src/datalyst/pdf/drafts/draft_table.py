from collections.abc import Sequence
from dataclasses import asdict, dataclass, field

from datalyst.connectors.files.importer import column_names
from datalyst.pdf.drafts.number_columns import normalize_number_column
from datalyst.pdf.drafts.open_table import OpenTable
from datalyst.pdf.drafts.page_joining import join_pages
from datalyst.pdf.drafts.separator_repair import repair_separators
from datalyst.pdf.drafts.symbol_repair import repair_symbols
from datalyst.pdf.drafts.table_naming import describe_table, name_table
from datalyst.pdf.page_content import Grid

NO_HEADER = "No column names were found. Type them in."


@dataclass
class DraftTable:
    """A table for a person to check. ``doubts`` say what to look at first."""

    name: str
    title: str
    pages: list[int]
    columns: list[str]
    rows: list[list[str]]
    about: str = ""
    scanned: bool = False
    doubts: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


def draft_tables(grids: Sequence[Grid], filename: str) -> list[DraftTable]:
    tables = join_pages(grids)
    drafts: list[DraftTable] = []
    for table in tables:
        if table.grid.is_scanned:
            _drop_empty_columns(table)
        rows = _rows_without_repeated_header(table)
        if not rows:
            continue
        columns = column_names(_titles(table))
        doubts = [
            *dict.fromkeys(table.doubts),
            *([] if table.has_header else [NO_HEADER]),
            *_repair_columns(rows, columns, table.grid.is_scanned),
        ]
        taken = [draft.name for draft in drafts]
        drafts.append(
            DraftTable(
                name=name_table(table, filename, len(tables) == 1, taken),
                title=table.grid.title,
                pages=table.pages,
                columns=columns,
                rows=rows,
                about=describe_table(table, filename),
                scanned=table.grid.is_scanned,
                doubts=doubts,
            )
        )
    return drafts


def _repair_columns(
    rows: list[list[str]], names: Sequence[str], is_scanned: bool
) -> list[str]:
    """Changes ``rows``, and returns what a person should check."""
    doubts = []
    for column, name in enumerate(names):
        if is_scanned:
            doubts += repair_symbols(rows, column, name)
            doubts += repair_separators(rows, column, name)
        doubts += normalize_number_column(rows, column, name)
    return doubts


def _drop_empty_columns(table: OpenTable) -> None:
    """A stroke on a scan that was taken for a line leaves an empty column without a name
    of its own. Only after all pages are joined: a column can be empty on one page."""
    names = table.columns
    kept = []
    for column, name in enumerate(names):
        has_own_name = bool(name) and (column == 0 or name != names[column - 1])
        if has_own_name or any(row[column] for row in table.rows):
            kept.append(column)
    if len(kept) < 2 or len(kept) == len(names):
        return
    dropped = {names[column] for column in range(len(names)) if column not in kept}
    table.doubts += [
        f'A column under "{name}" has nothing in it, and was left out.'
        for name in sorted(filter(None, dropped))
    ]
    table.columns = [names[column] for column in kept]
    table.rows = [[row[column] for column in kept] for row in table.rows]


def _rows_without_repeated_header(table: OpenTable) -> list[list[str]]:
    header = [name.lower() for name in table.columns]
    return [
        row
        for row in table.rows
        if any(row) and [value.lower() for value in row] != header
    ]


def _titles(table: OpenTable) -> list[str]:
    titles = [name or f"column {i}" for i, name in enumerate(table.columns, 1)]
    if table.has_header and not table.columns[0]:
        titles[0] = "item"
    return titles
