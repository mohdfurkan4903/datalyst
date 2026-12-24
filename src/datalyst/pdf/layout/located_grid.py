from dataclasses import dataclass

from datalyst.pdf.page_content import Grid


@dataclass(frozen=True)
class LocatedGrid:
    grid: Grid
    top: float
