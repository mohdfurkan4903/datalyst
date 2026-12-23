from collections import defaultdict
from collections.abc import Iterable

from datalyst.pdf.page_content import HorizontalRule

DRAWN_SHARE = 0.7


def find_horizontal_rules(edges: Iterable[dict]) -> list[HorizontalRule]:
    """The left, right and height of the lines across the page, drawn in one piece or
    cell by cell."""
    pieces_by_height: dict[int, list[dict]] = defaultdict(list)
    for edge in edges:
        if edge["orientation"] == "h":
            pieces_by_height[round(edge["top"])].append(edge)
    rules = []
    for y, pieces in sorted(pieces_by_height.items()):
        left = min(piece["x0"] for piece in pieces)
        right = max(piece["x1"] for piece in pieces)
        drawn = sum(piece["x1"] - piece["x0"] for piece in pieces)
        if drawn > DRAWN_SHARE * (right - left) > 0:
            rules.append((left, right, float(y)))
    return rules
