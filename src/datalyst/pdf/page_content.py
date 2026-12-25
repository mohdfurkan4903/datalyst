from dataclasses import dataclass, field
from typing import Any, NotRequired, TypedDict

Box = tuple[float, float, float, float]
ColumnRange = tuple[float, float]
HorizontalRule = tuple[float, float, float]
Cells = list[list[str]]
# The side that a merged cell covers each place from, or None.
Covered = list[list[str | None]]

LEFT, ABOVE = "left", "above"


class Word(TypedDict):
    """WARNING: rows and columns are found differently on a scan, and ``text_id`` is how
    ``is_from_scan`` knows. Never set it for the text of a PDF, and always for a scan."""

    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    # Only in the text of a PDF, and only when it is True.
    no_space_before: NotRequired[bool]
    # Only on a scan. Words that were read as one text have the same text_id.
    text_id: NotRequired[int]
    score: NotRequired[float]


def is_from_scan(word: Word) -> bool:
    return "text_id" in word


@dataclass
class Grid:
    """``covered`` holds the side (LEFT or ABOVE) that a merged cell extends from,
    or None. ``header_rows`` is None while the number is unknown. ``headings`` are the
    lines right above the table, which the next page may repeat."""

    page: int
    cells: Cells
    covered: Covered
    left: float
    right: float
    title: str = ""
    headings: list[str] = field(default_factory=list)
    amount_unit: str = ""
    header_rows: int | None = None
    is_first_on_page: bool = True
    is_last_on_page: bool = True
    is_scanned: bool = False
    column_ranges: list[ColumnRange] = field(default_factory=list)
    is_too_small: bool = False
    continues_previous_page: bool = False
    doubts: list[str] = field(default_factory=list)


@dataclass
class PageContent:
    number: int
    width: float
    height: float
    words: list[Word]
    ruled_grids: list[Grid] = field(default_factory=list)
    ruled_boxes: list[Box] = field(default_factory=list)
    horizontal_rules: list[HorizontalRule] = field(default_factory=list)
    show_through_texts: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, values: dict[str, Any]) -> "PageContent":
        grids = [Grid(**grid) for grid in values["ruled_grids"]]
        return cls(**{**values, "ruled_grids": grids})


@dataclass(frozen=True)
class TextPage:
    """``content`` is None for a scan or an empty page. ``has_hidden_text`` marks a scan
    with the text that another program recognised behind it."""

    number: int
    is_scan: bool
    has_hidden_text: bool
    picture_boxes: list[Box]
    content: PageContent | None

    @classmethod
    def from_dict(cls, values: dict[str, Any]) -> "TextPage":
        content = values["content"] and PageContent.from_dict(values["content"])
        return cls(**{**values, "content": content})


@dataclass(frozen=True)
class ScannedPage:
    """``turn`` is how far the picture had to be turned clockwise, in degrees. ``score``
    says how well the page could be read, from 0 to 1."""

    content: PageContent
    turn: int
    score: float

    @classmethod
    def from_dict(cls, values: dict[str, Any]) -> "ScannedPage":
        content = PageContent.from_dict(values["content"])
        return cls(**{**values, "content": content})
