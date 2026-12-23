"""Finds the tables on one page of a PDF: those drawn with lines, and those that
are only lined up with white space, as most financial reports are."""

import itertools
import re
from dataclasses import dataclass, field
from statistics import median

LEFT, ABOVE = "left", "above"
_DIGIT = re.compile(r"\d")
# The dots that lead from a label to its number.
# "(₹ in lakhs)", "Amounts in thousands of US dollars", "$ millions", "USD '000".
UNIT = re.compile(
    r"\b(thousands?|millions?|billions?|lakhs?|lacs?|crores?|mn|bn|tsd|mio)\b|'000|’000",
    re.IGNORECASE,
)
LEADER = re.compile(r"(\s*\.){3,}\s*$")
# Characters whose font doesn't say which letter they are.
_UNREADABLE = re.compile(r"\(cid:\d+\)|�")


@dataclass
class Grid:
    """A table as it is on the page, before its header is told from its rows."""

    page: int
    cells: list[list[str]]
    # Where a merged cell covers others: the side its text is on, or None.
    covered: list[list[str | None]]
    left: float
    right: float
    title: str = ""
    unit: str = ""  # such as "₹ in lakhs", printed above the table
    # How many rows at the top are names. None: still to be found out.
    header_rows: int | None = None
    first: bool = True  # nothing but text above it on the page
    last: bool = True
    scanned: bool = False
    doubts: list[str] = field(default_factory=list)


@dataclass
class _Cell:
    words: list[dict]

    @property
    def x0(self) -> float:
        return self.words[0]["x0"]

    @property
    def x1(self) -> float:
        return max(w["x1"] for w in self.words)

    @property
    def text(self) -> str:
        return " ".join(w["text"] for w in self.words)


@dataclass
class _Line:
    cells: list[_Cell]
    top: float
    bottom: float

    @property
    def height(self) -> float:
        return self.bottom - self.top


@dataclass
class _Found:
    grid: Grid
    top: float


def unreadable_share(text: str) -> float:
    """How much of a page's text has no known letters."""
    bad = len(_UNREADABLE.findall(text))
    good = len("".join(_UNREADABLE.sub("", text).split()))
    return bad / (bad + good) if bad else 0.0


def page_tables(page, number: int) -> list[Grid]:
    """The tables on a pdfplumber page, from top to bottom."""
    words = page.extract_words(x_tolerance_ratio=0.2, use_text_flow=False)
    lines = _lines(words)
    found, boxes = [], []
    for table in page.find_tables():
        grid = _drawn(table, words, number)
        if grid is None or any(_inside(table.bbox, box) for box in boxes):
            continue
        boxes.append(table.bbox)
        grid.title = _title(lines, table.bbox[1])
        grid.unit = _unit(lines, table.bbox[1])
        found.append(_Found(grid, table.bbox[1]))
    loose = [w for w in words if not any(_within(w, box) for box in boxes)]
    found += _aligned(_lines(loose), number)
    found.sort(key=lambda f: f.top)
    grids = [f.grid for f in found]
    for i, grid in enumerate(grids):
        grid.first, grid.last = i == 0, i == len(grids) - 1
    return grids


# --- Tables drawn with lines -------------------------------------------------


def _drawn(table, words: list[dict], number: int) -> Grid | None:
    texts = table.extract(x_tolerance_ratio=0.2)
    rows = table.rows
    width = max((len(r) for r in texts), default=0)
    if len(rows) < 2 or width < 2:
        return None
    cells: list[list[str]] = []
    covered: list[list[str | None]] = []
    for text, row in zip(texts, rows, strict=True):
        if (split := _several_rows(row, text, words)) is not None:
            cells += split
            covered += [[None] * width for _ in split]
            continue
        cells.append([_one_line(value) for value in text])
        covered.append(
            [
                None if box is not None else _covering(table, row, rows, column)
                for column, box in enumerate(row.cells)
            ]
        )
    filled = sum(1 for row in cells for value in row if value)
    columns = sum(1 for c in range(width) if any(row[c] for row in cells))
    if columns < 2 or filled < 4 or filled < 0.2 * len(cells) * width:
        return None  # a frame, or a chart's grid
    x0, _, x1, _ = table.bbox
    return Grid(number, cells, covered, x0, x1)


def _several_rows(row, text: list, words: list[dict]) -> list[list[str]] | None:
    """The rows in one drawn row: some tables have lines between columns only."""
    counts = [len(v.split("\n")) for v in text if v and v.strip()]
    if len(counts) < 2 or max(counts) < 3:
        return None
    full = max(counts)
    if sum(1 for c in counts if c == full) < max(2, 0.6 * len(counts)):
        return None
    values = [v.split("\n") for v in text if v and v.count("\n") + 1 == full]
    if not any(sum(bool(_DIGIT.search(v)) for v in c) >= full * 0.6 for c in values):
        return None  # wrapped text, not values under each other
    boxes = row.cells
    inside = [w for w in words if any(b and _within(w, b) for b in boxes)]
    split = []
    for line in _lines(inside):
        every = [w for cell in line.cells for w in cell.words]
        split.append(
            [
                " ".join(w["text"] for w in every if box and _within(w, box))
                for box in boxes
            ]
        )
    return split


def _covering(table, row, rows, column: int) -> str | None:
    """Which way the merged cell lies that covers this place, if one does."""
    boxes = [r.cells[column] for r in rows if column < len(r.cells) and r.cells[column]]
    if not boxes:
        return LEFT
    x = (min(b[0] for b in boxes) + min(b[2] for b in boxes)) / 2
    y = (row.bbox[1] + min(row.bbox[3], _next_top(row, rows))) / 2
    for left, top, right, bottom in table.cells:
        if left <= x <= right and top <= y <= bottom:
            return LEFT if top >= row.bbox[1] - 1 else ABOVE
    return None


def _next_top(row, rows) -> float:
    return min((r.bbox[1] for r in rows if r.bbox[1] > row.bbox[1] + 1), default=1e9)


# --- Tables lined up with white space ----------------------------------------


def _aligned(lines: list[_Line], number: int) -> list[_Found]:
    found = []
    for start, end in _regions(lines):
        region = lines[start:end]
        zones = _zones(region)
        if len(zones) < 2:
            continue
        cells, covered = [], []
        for line in region:
            row, cover = _placed(line, zones)
            cells.append(row)
            covered.append(cover)
        if _is_prose(cells):
            continue
        title = _title(lines, region[0].top)
        grid = Grid(number, cells, covered, zones[0][0], zones[-1][1], title)
        grid.unit = _unit(lines, region[0].top)
        found.append(_Found(grid, region[0].top))
    return found


def _regions(lines: list[_Line]) -> list[tuple[int, int]]:
    """Runs of lines that have something in two places or more. A heading of one
    piece may stand between them."""
    regions = []
    i = 0
    while i < len(lines):
        if len(lines[i].cells) < 2:
            i += 1
            continue
        last, j = i, i + 1
        while j < len(lines) and j - last <= 2:
            far = 2.6 * max(lines[j].height, lines[j - 1].height)
            if lines[j].top - lines[j - 1].bottom > far or _new_table(lines, i, j):
                break
            if len(lines[j].cells) >= 2:
                last = j
            j += 1
        rows = [ln for ln in lines[i : last + 1] if len(ln.cells) >= 2]
        if len(rows) >= 3:
            regions.append((i, last + 1))
        i = last + 1
    return regions


def _new_table(lines: list[_Line], start: int, at: int) -> bool:
    """Whether a heading between rows starts another table: it is set larger than
    the rows, or names of columns follow it."""
    line = lines[at]
    if len(line.cells) > 1:
        return False
    if line.height > 1.15 * median(ln.height for ln in lines[start:at]):
        return True
    after = lines[at + 1] if at + 1 < len(lines) else None
    return (
        after is not None
        and at - start >= 3
        and len(after.cells) > 1
        and not any(_DIGIT.search(c.text) for c in after.cells)
        and any(_DIGIT.search(c.text) for c in lines[at - 1].cells)
    )


def _zones(region: list[_Line]) -> list[tuple[float, float]]:
    """Where the columns are, taken first from the rows with the most values."""
    zones: list[list[float]] = []
    bridges: list[tuple[float, float]] = []
    for line in sorted(region, key=lambda ln: -len(ln.cells)):
        for cell in line.cells:
            over = [z for z in zones if _overlaps(cell.x0, cell.x1, *z)]
            if not over:
                zones.append([cell.x0, cell.x1])
            elif len(over) == 1:
                others = [z for z in zones if z is not over[0]]
                low = max((z[1] for z in others if z[1] <= over[0][0]), default=-1e9)
                high = min((z[0] for z in others if z[0] >= over[0][1]), default=1e9)
                over[0][0] = max(min(over[0][0], cell.x0), low)
                over[0][1] = min(max(over[0][1], cell.x1), high)
            elif not _gaps_at(cell, over):
                bridges.append((cell.x0, cell.x1))
    zones.sort()
    # Two "columns" most rows write across are one.
    merged: list[list[float]] = []
    for zone in zones:
        across = (
            sum(1 for a, b in bridges if a < merged[-1][1] and b > zone[0])
            if merged
            else 0
        )
        if merged and across > len(region) / 2:
            merged[-1][1] = zone[1]
        else:
            merged.append(zone)
    return [(a, b) for a, b in merged]


def _overlaps(a0: float, a1: float, b0: float, b1: float) -> bool:
    shared = min(a1, b1) - max(a0, b0)
    return shared > 0.3 * max(1.0, min(a1 - a0, b1 - b0))


def _gaps_at(cell: _Cell, zones: list) -> bool:
    """Whether the words fall apart between the columns, so each has its own."""
    ordered = sorted(zones)
    for (_, end), (start, _) in itertools.pairwise(ordered):
        middle = (end + start) / 2
        if not any(
            a["x1"] <= middle + 1 and b["x0"] >= middle - 1
            for a, b in zip(cell.words, cell.words[1:], strict=False)
        ):
            return False
    return True


def _placed(line: _Line, zones: list) -> tuple[list[str], list[str | None]]:
    texts: list[list[str]] = [[] for _ in zones]
    cover: list[str | None] = [None] * len(zones)
    for cell in line.cells:
        over = [i for i, z in enumerate(zones) if _overlaps(cell.x0, cell.x1, *z)]
        if not over:
            over = [_nearest(cell.x0, cell.x1, zones)]
        if len(over) > 1 and _gaps_at(cell, [zones[i] for i in over]):
            for word in cell.words:
                texts[_nearest(word["x0"], word["x1"], zones)].append(word["text"])
            continue
        texts[over[0]].append(cell.text)
        for i in over[1:]:
            cover[i] = LEFT
    row = [" ".join(t) for t in texts]
    return row, [None if text else side for text, side in zip(row, cover, strict=True)]


def _nearest(x0: float, x1: float, zones: list) -> int:
    def distance(i: int) -> float:
        a, b = zones[i]
        shared = min(x1, b) - max(x0, a)
        return -shared

    return min(range(len(zones)), key=distance)


def _is_prose(cells: list[list[str]]) -> bool:
    """Text set in columns lines up like a table, but has sentences in it."""
    values = [v for row in cells for v in row if v]
    long = sum(1 for v in values if len(v.split()) > 5)
    numbers = sum(1 for v in values if _DIGIT.search(v))
    return long > 0.6 * len(values) and numbers < 0.35 * len(values)


# --- Words and lines ---------------------------------------------------------


def _lines(words: list[dict]) -> list[_Line]:
    rows: list[list[dict]] = []
    for word in sorted(words, key=lambda w: (w["top"] + w["bottom"]) / 2):
        middle = (word["top"] + word["bottom"]) / 2
        if rows:
            before = rows[-1]
            top = median(w["top"] for w in before)
            bottom = median(w["bottom"] for w in before)
            if top + 0.2 * (bottom - top) <= middle <= bottom - 0.2 * (bottom - top):
                before.append(word)
                continue
        rows.append([word])
    lines = []
    for row in rows:
        row.sort(key=lambda w: w["x0"])
        height = median(w["bottom"] - w["top"] for w in row)
        cells = [_Cell([row[0]])]
        for word in row[1:]:
            if word["x0"] - cells[-1].x1 > max(4.0, 0.9 * height):
                cells.append(_Cell([word]))
            else:
                cells[-1].words.append(word)
        lines.append(
            _Line(
                _without_dots(cells),
                min(w["top"] for w in row),
                max(w["bottom"] for w in row),
            )
        )
    return [line for line in lines if line.cells]


def _without_dots(cells: list[_Cell]) -> list[_Cell]:
    """Leaves out the dots that lead from a label to its number."""
    kept = []
    for cell in cells:
        words = []
        for word in cell.words:
            text = LEADER.sub("", word["text"])
            if text.strip(". ") or word["text"] == ".":
                words.append({**word, "text": text})
        while len(words) > 1 and words[-1]["text"] == ".":
            words.pop()
        if words and not all(w["text"] == "." for w in words):
            kept.append(_Cell(words))
    return kept


def _title(lines: list[_Line], top: float) -> str:
    """The heading right above a table, if there is one."""
    headings = []
    for line in reversed([ln for ln in lines if ln.bottom <= top + 1][-3:]):
        text = " ".join(c.text for c in line.cells)
        if (
            top - line.bottom > 3 * line.height
            or len(line.cells) != 1
            or len(text.split()) > 12
            or text[-1] in ".;,"
        ):
            break
        headings.append((line.height, text))
        top = line.top
    # The largest letters are the heading; "As at 31 March" under it is not.
    return max(headings, key=lambda h: h[0])[1] if headings else ""


def _unit(lines: list[_Line], top: float) -> str:
    """What the amounts are counted in, when a line above the table says so."""
    for line in reversed([ln for ln in lines if ln.bottom <= top + 1][-4:]):
        if top - line.bottom > 5 * line.height:
            break
        for cell in line.cells:
            if UNIT.search(cell.text) and len(cell.words) <= 10:
                return cell.text.strip("()[] ")
        top = line.top
    return ""


def _one_line(text: str | None) -> str:
    return " ".join((text or "").split())


def _within(word: dict, box) -> bool:
    x = (word["x0"] + word["x1"]) / 2
    y = (word["top"] + word["bottom"]) / 2
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def _inside(inner, outer) -> bool:
    x, y = (inner[0] + inner[2]) / 2, (inner[1] + inner[3]) / 2
    return outer[0] <= x <= outer[2] and outer[1] <= y <= outer[3]
