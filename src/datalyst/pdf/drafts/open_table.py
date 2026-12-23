from dataclasses import dataclass

from datalyst.pdf.page_content import Grid

Rows = list[list[str]]


@dataclass
class OpenTable:
    """A table that the next page can still add rows to. ``used_columns`` are the columns
    of the grid that have something in them."""

    grid: Grid
    pages: list[int]
    columns: list[str]
    rows: Rows
    has_header: bool
    doubts: list[str]
    used_columns: list[int]
