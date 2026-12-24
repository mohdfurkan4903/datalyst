from collections.abc import Sequence
from typing import Any

RuledLine = dict[str, Any]

SAME_PLACE = 1.5


def horizontal_line(x0: float, x1: float, y: float) -> RuledLine:
    return _line(x0, x1, y, y, orientation="h")


def vertical_line(x: float, top: float, bottom: float) -> RuledLine:
    return _line(x, x, top, bottom, orientation="v")


def _line(
    x0: float, x1: float, top: float, bottom: float, orientation: str
) -> RuledLine:
    """The keys are those of an edge in pdfplumber, which finds the cells between them."""
    return {
        "x0": x0,
        "x1": x1,
        "top": top,
        "bottom": bottom,
        "width": x1 - x0,
        "height": bottom - top,
        "orientation": orientation,
    }


def is_horizontal(line: RuledLine) -> bool:
    return line["orientation"] == "h"


def is_vertical(line: RuledLine) -> bool:
    return line["orientation"] == "v"


def group_by_place(lines: Sequence[RuledLine], side: str) -> list[list[RuledLine]]:
    """Groups the lines whose ``side``, such as "top" or "x0", is at the same place."""
    groups: list[list[RuledLine]] = []
    for line in sorted(lines, key=lambda line: line[side]):
        if groups and line[side] - groups[-1][-1][side] < SAME_PLACE:
            groups[-1].append(line)
        else:
            groups.append([line])
    return groups
