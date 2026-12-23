"""Finds the tables on one page of a PDF: those drawn with lines, and those that
are only lined up with white space, as most financial reports are."""

import itertools
import re
from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from math import inf
from statistics import median

LEFT, ABOVE = "left", "above"
_DIGIT = re.compile(r"\d")
# "(₹ in lakhs)", "Amounts in thousands of US dollars", "$ millions", "USD '000".
UNIT = re.compile(
    r"\b(thousands?|millions?|billions?|lakhs?|lacs?|crores?|mn|bn|tsd|mio)\b|'000|’000",
    re.IGNORECASE,
)
# The dots that lead from a label to its number.
LEADER = re.compile(r"(\s*\.){3,}\s*$")
_AMOUNT = re.compile(
    r"[-+(−–\s]*(?:[$€£¥₹]|[A-Z]{3}|Rs\.?)?[-(\s]*(?:\d[\d.,'’\s]*|\.\d+)\s*%?\s*"
    r"(?:[$€£¥₹]|[A-Z]{3})?[\s)%-]*"
)
# "1.", "2.3", "(a)", "iv)", "[7]" and bullets: what a list has in front.
_MARK = re.compile(
    r"[•●○◦▪■‣·*\-–−—\uf0b7\uf0a7]|[(\[]?(\d{1,3}(\.\d{1,3})*|[a-z]|[ivxlc]+)[.)\]]*",
    re.IGNORECASE,
)
_SECTION = re.compile(
    r"\s*(\d+(\.\d+)*\.?|[A-Z]\.|chapter|part|appendix)\s", re.IGNORECASE
)
_CONTENTS = re.compile(r"\b(contents|index|inhalt|sommaire|índice)\b", re.IGNORECASE)
_ROMAN = re.compile(r"[ivxlc]+", re.IGNORECASE)
_YEAR = re.compile(r"(FY\s?)?(19|20)\d{2}([-/]\d{2,4})?")
LONG = 5  # more words than this in a cell: a sentence, not a value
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
    # Where the columns are, in a table without lines.
    zones: list = field(default_factory=list)
    small: bool = False  # too little to be a table of its own
    goes_on: bool = False  # the rows of the table of the page before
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


@dataclass
class Sheet:
    """What is on a page, before its tables are known."""

    number: int
    width: float
    height: float
    words: list[dict]
    drawn: list[Grid] = field(default_factory=list)
    boxes: list[tuple] = field(default_factory=list)  # of the drawn tables
    rules: list[tuple] = field(default_factory=list)  # level lines: x0, x1, y
    left_out: list[str] = field(default_factory=list)  # texts from the back


def read_sheet(page, number: int) -> Sheet:
    """What is on a pdfplumber page."""
    page = page.filter(lambda o: o["object_type"] != "char" or not _slanted(o))
    words = [
        {key: w[key] for key in ("text", "x0", "x1", "top", "bottom")}
        for w in page.extract_words(x_tolerance_ratio=0.2, use_text_flow=False)
    ]
    _mark_apart(words, page.chars)
    sheet = Sheet(number, page.width, page.height, words)
    sheet.rules = level_rules(page.edges)
    for table in page.find_tables():
        add_drawn(sheet, table, table.extract(x_tolerance_ratio=0.2))
    return sheet


def _mark_apart(words: list[dict], chars: list[dict]) -> None:
    """Marks words with no space written before them. Programs write the spaces
    inside a cell, but none between two cells, however close they are."""
    spaces: dict[int, list[float]] = defaultdict(list)
    for c in chars:
        if c["text"].isspace():
            spaces[round((c["top"] + c["bottom"]) / 4)].append((c["x0"] + c["x1"]) / 2)
    rows: dict[int, list[dict]] = defaultdict(list)
    for w in words:
        rows[round((w["top"] + w["bottom"]) / 4)].append(w)
    written, missing = 0, []
    for place, row in rows.items():
        near = [x for i in (place - 1, place, place + 1) for x in spaces.get(i, ())]
        row.sort(key=lambda w: w["x0"])
        for before, word in itertools.pairwise(row):
            if any(before["x1"] - 1 <= x <= word["x0"] + 1 for x in near):
                written += 1
            else:
                missing.append(word)
    # Some programs write no spaces at all: then it says nothing.
    if written >= 3:
        for word in missing:
            word["apart"] = True


def _slanted(char: dict) -> bool:
    """A word such as DRAFT printed across the page."""
    a, b = abs(char["matrix"][0]), abs(char["matrix"][1])
    return min(a, b) > 0.1 * max(a, b)


def sheet_tables(
    sheet: Sheet,
    body: tuple[float, float] | None = None,
    before: Grid | None = None,
) -> list[Grid]:
    """The tables on a page, from top to bottom. ``body`` is where the page's own
    text starts and ends, without what every page repeats; ``before`` is the last
    table of the page before, which may go on here."""
    top, bottom = body or (-1e9, 1e9)
    words = [w for w in sheet.words if top <= (w["top"] + w["bottom"]) / 2 <= bottom]
    lines = _lines(words)
    found = []
    boxes = []
    for grid, box in zip(sheet.drawn, sheet.boxes, strict=True):
        grid.goes_on = before is not None and _same_columns(before, grid)
        # A row or two is a table only if it goes on from the page before.
        above = lines and lines[0].bottom < box[1]
        if grid.small and (above or not grid.goes_on):
            continue
        boxes.append(box)
        grid.title = _title(lines, box[1])
        grid.unit = _unit(lines, box[1])
        found.append(_Found(grid, box[1]))
    loose = [w for w in words if not any(_within(w, box) for box in boxes)]
    for part in _text_columns(_lines(loose)):
        rest = part
        if before is not None and before.zones:
            going_on, rest = _going_on(part, before.zones, sheet)
            found += going_on
        found += _aligned(rest, sheet.number, sheet.rules)
    found.sort(key=lambda f: f.top)
    grids = [half for f in found for half in _side_by_side(f.grid)]
    for i, grid in enumerate(grids):
        grid.first, grid.last = i == 0, i == len(grids) - 1
    return grids


def _same_columns(before: Grid, grid: Grid) -> bool:
    return (
        not before.zones
        and len(before.cells[0]) == len(grid.cells[0])
        and abs(before.left - grid.left) < 5
        and abs(before.right - grid.right) < 5
    )


def tables(sheets: Sequence[Sheet]) -> list[Grid]:
    """The tables on the pages, in order."""
    found: list[Grid] = []
    last: Grid | None = None
    for sheet, body in zip(sheets, bodies(sheets), strict=True):
        if last is not None and last.page != sheet.number - 1:
            last = None
        grids = sheet_tables(sheet, body, last)
        _left_out(sheet, [*grids, *([last] if last else [])], found)
        last = grids[-1] if grids else None
        found += grids
    return found


def _left_out(sheet: Sheet, grids: list[Grid], earlier: list[Grid]) -> None:
    """Points out a line that looks like a row of a table but is in none."""
    seen = {
        _plain("".join(cell or "" for cell in row))
        for grid in [*grids, *earlier[-3:]]  # names are printed again on every page
        for row in grid.cells
    }
    for line in _lines(sheet.words):
        # Each by itself: text on several lines is one cell in the table.
        texts = [_plain(c.text) for c in line.cells]
        if len(texts) < 2 or any(all(t in row for t in texts) for row in seen):
            continue
        for grid in grids:
            places = {
                i
                for c in line.cells
                for i, (a, b) in enumerate(grid.zones or [])
                if c.x0 < b and c.x1 > a
            }
            if len(places) == len(line.cells) and 2 * len(places) > len(grid.zones):
                row = " | ".join(c.text for c in line.cells)[:80]
                grid.doubts.append(
                    f'Page {sheet.number}: "{row}" looks like a row, but is not in '
                    "the table. Add it if it belongs there."
                )
                break


def _plain(text: str) -> str:
    return re.sub(r"[\W_]+", "", text)


def add_drawn(sheet: Sheet, table, texts: list) -> None:
    grid = _drawn(table, texts, sheet)
    if grid is None or any(_inside(table.bbox, box) for box in sheet.boxes):
        return
    sheet.drawn.append(grid)
    sheet.boxes.append(table.bbox)


def level_rules(edges: Iterable[dict]) -> list[tuple[float, float, float]]:
    """The level lines on the page, drawn in one piece or cell by cell."""
    level: dict[int, list[dict]] = {}
    for edge in edges:
        if edge["orientation"] == "h":
            level.setdefault(round(edge["top"]), []).append(edge)
    rules = []
    for y, pieces in sorted(level.items()):
        x0, x1 = min(e["x0"] for e in pieces), max(e["x1"] for e in pieces)
        if sum(e["x1"] - e["x0"] for e in pieces) > 0.7 * (x1 - x0) > 0:
            rules.append((x0, x1, float(y)))
    return rules


# --- What every page repeats --------------------------------------------------


def bodies(sheets: Sequence[Sheet]) -> list[tuple[float, float]]:
    """Where each page's own text starts and ends: the title, date and page number
    printed on every page would otherwise become part of a table."""
    every = [_lines(sheet.words) for sheet in sheets]
    cuts = [[-1e9, 1e9] for _ in sheets]
    for from_top in (True, False):
        edges = [_edge(ln, sh, from_top) for ln, sh in zip(every, sheets, strict=True)]
        counts = Counter(
            key for edge in edges for key in {k for ln in edge for k in _keys(ln)}
        )
        seen: set[str] = set()
        for lines, edge, cut in zip(every, edges, cuts, strict=True):
            repeated = [
                ln
                for ln in edge
                if counts[_repeated(ln)] > 1
                or all(counts[k] > 1 for k in _keys(ln)[1:])
            ]
            # Whatever is farther out than a repeated line belongs to it.
            while repeated and (
                _heads_a_table(lines, repeated[-1], seen)
                or not _apart(lines, repeated[-1], from_top)
                or _takes_rows(edge, repeated)
            ):
                repeated.pop()
            seen |= {_repeated(ln) for ln in repeated}
            if repeated and from_top:
                cut[0] = repeated[-1].bottom
            elif repeated:
                cut[1] = repeated[-1].top
    return [(a, b) for a, b in cuts]


def _takes_rows(edge: list[_Line], repeated: list[_Line]) -> bool:
    """Whether rows of a table are farther out than the repeated line: then only a
    word in them is the same on two pages."""
    others = [ln for ln in edge[: edge.index(repeated[-1])] if ln not in repeated]
    return len(others) > 2 or any(len(ln.cells) > 3 for ln in others)


def _apart(lines: list[_Line], line: _Line, from_top: bool) -> bool:
    """Whether there is space between the line and the page's own text."""
    at = lines.index(line)
    inner = lines[at + 1 : at + 8] if from_top else lines[max(0, at - 7) : at]
    if not inner:
        return True
    gap = inner[0].top - line.bottom if from_top else line.top - inner[-1].bottom
    gaps = [b.top - a.bottom for a, b in itertools.pairwise(inner)]
    gaps = [g for g in gaps if g < 3 * line.height]  # not down to the page number
    # More than between the rows of a table.
    return gap > max(0.8 * line.height, 1.3 * median(gaps) if gaps else 0)


def _edge(lines: list[_Line], sheet: Sheet, from_top: bool) -> list[_Line]:
    if from_top:
        return [ln for ln in lines[:5] if ln.bottom < 0.15 * sheet.height]
    return [ln for ln in lines[:-6:-1] if ln.top > 0.85 * sheet.height]


def _keys(line: _Line) -> list[str]:
    """The line, and each piece of it: on a tilted scan the pieces of one line can
    be on two."""
    # With their numbers: without them, every row of amounts would look the same.
    pieces = [re.sub(r"[^\w]+", "", c.text.lower()) or "-" for c in line.cells]
    return [_repeated(line), *pieces]


def _repeated(line: _Line) -> str:
    """The line without the page number."""
    words = " ".join(c.text for c in line.cells).lower().split()
    if len(words) > 1:
        words = [
            w for i, w in enumerate(words) if i % (len(words) - 1) or not _is_page(w)
        ]
    text = " ".join(words) or "#"
    # "Page 3 of 7". In a line of several pieces, numbers tell rows apart.
    text = re.sub(r"\d+", "#", text) if len(line.cells) == 1 else text
    return re.sub(r"[^\w#]+", "", text)


def _is_page(word: str) -> bool:
    return bool(_ROMAN.fullmatch(word) or word.strip("-–—|").isdigit())


def _heads_a_table(lines: list[_Line], line: _Line, seen: set[str]) -> bool:
    """Names of columns are repeated too. They sit right on the first row."""
    if len(line.cells) < 2 or _repeated(line) in seen:
        return False
    at = lines.index(line)
    if at + 1 >= len(lines):
        return False
    near = [b.top - a.bottom for a, b in itertools.pairwise(lines[at + 1 : at + 7])]
    usual = median(near) if near else 0
    if lines[at + 1].top - line.bottom > max(line.height, 1.6 * usual):
        return False
    below = [c for ln in lines[at + 1 : at + 4] for c in ln.cells]
    over = [
        c for c in line.cells if any(_overlaps(c.x0, c.x1, b.x0, b.x1) for b in below)
    ]
    return len(over) >= max(2, 0.6 * len(line.cells))


# --- Text in columns ---------------------------------------------------------


def _text_columns(lines: list[_Line]) -> list[list[_Line]]:
    """The lines of each column of text by itself, as in articles: side by side
    they would look like the rows of a table."""
    starts: list[list[_Cell]] = []
    for cell in sorted((c for ln in lines for c in ln.cells), key=lambda c: c.x0):
        if len(cell.text.split()) < 4:
            continue
        if starts and cell.x0 - starts[-1][0].x0 < 6:
            starts[-1].append(cell)
        else:
            starts.append([cell])
    columns: list[tuple[float, float]] = []
    for cells in starts:
        x0, x1 = cells[0].x0, _high(c.x1 for c in cells)
        if len(cells) < 8:
            continue
        if columns and x0 < columns[-1][1]:
            continue  # indented text of the same column
        columns.append((x0, x1))
    widths = [b - a for a, b in columns]
    if len(columns) < 2 or min(widths) < 0.5 * max(widths):
        return [lines]
    gutters = [(a[1] + b[0]) / 2 for a, b in itertools.pairwise(columns)]
    parts: list[list[dict]] = [[] for _ in range(len(columns) + 1)]
    for line in lines:
        crossing = any(
            c.x0 < g - 3 and c.x1 > g + 3 for c in line.cells for g in gutters
        )
        for cell in line.cells:
            place = sum(1 for g in gutters if cell.x0 >= g - 3)
            parts[-1 if crossing else place] += cell.words
    return [_lines(words) for words in parts if words]


def _high(values: Iterable[float]) -> float:
    """The largest but for a few stray ones."""
    ordered = sorted(values)
    return ordered[int(0.9 * (len(ordered) - 1))]


def _side_by_side(grid: Grid) -> list[Grid]:
    """Two tables next to each other share their lines. The same names of columns
    twice in a row show it."""
    width = len(grid.cells[0])
    for at, row in enumerate(grid.cells[:3]):
        used = [c for c in range(width) if row[c]]
        for parts in (2, 3, 4):
            each = len(used) // parts
            if each < 2 or len(used) % parts or used[0]:
                continue
            groups = [used[i * each : (i + 1) * each] for i in range(parts)]
            names = [[row[c].lower() for c in g] for g in groups]
            if len(set(names[0])) < each or any(n != names[0] for n in names):
                continue
            if any(_AMOUNT.fullmatch(n) for n in names[0]):
                continue
            edges = [g[0] for g in groups] + [width]
            return [
                _part(grid, at, 0 if i == 0 else edges[i], edges[i + 1])
                for i in range(parts)
            ]
    return [grid]


def _part(grid: Grid, at: int, start: int, end: int) -> Grid:
    above = [v for row in grid.cells[:at] for v in row[start:end] if v]
    rows = [i for i in range(at, len(grid.cells)) if any(grid.cells[i][start:end])]
    share = (grid.right - grid.left) / len(grid.cells[0])
    return replace(
        grid,
        cells=[grid.cells[i][start:end] for i in rows],
        covered=[grid.covered[i][start:end] for i in rows],
        left=grid.left + start * share,
        right=grid.left + end * share,
        title=" ".join(above) or grid.title,
        doubts=list(grid.doubts),
    )


# --- Tables drawn with lines -------------------------------------------------


def _drawn(table, texts: list, sheet: Sheet) -> Grid | None:
    rows = table.rows
    width = max((len(r) for r in texts), default=0)
    if width < 2:
        return None
    cells: list[list[str]] = []
    covered: list[list[str | None]] = []
    doubts: list[str] = []
    for text, row in zip(texts, rows, strict=True):
        if (
            split := _several_rows(row, text, sheet.words, sheet.rules, doubts)
        ) is not None:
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
    if columns < 2 or filled < 0.2 * len(cells) * width:
        return None  # a frame, or a chart's grid
    small = len(cells) < 2 or filled < 4
    x0, _, x1, _ = table.bbox
    return Grid(sheet.number, cells, covered, x0, x1, doubts=doubts, small=small)


def _several_rows(
    row, text: list, words: list[dict], rules: list[tuple], doubts: list[str]
) -> list[list[str]] | None:
    """The rows in one drawn row: some tables have lines between columns only."""
    stacked = [v.split("\n") for v in text if v and "\n" in v]
    if not any(
        sum(1 for v in values if _AMOUNT.fullmatch(v)) > 0.6 * len(values)
        for values in stacked
    ):
        return None  # wrapped text, not values under each other
    boxes = row.cells
    lines = _lines([w for w in words if any(b and _within(w, b) for b in boxes)])
    split = []
    for line in lines:
        every = [w for cell in line.cells for w in cell.words]
        split.append(
            [
                " ".join(w["text"] for w in every if box and _within(w, box))
                for box in boxes
            ]
        )
    nothing: list[list[str | None]] = [[None] * len(boxes) for _ in split]
    return _joined_lines(lines, split, nothing, rules, doubts)[0]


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


def _going_on(
    lines: list[_Line], zones: list, sheet: Sheet
) -> tuple[list[_Found], list[_Line]]:
    """The rows at the top of a page that belong to the table of the page before,
    however few they are."""
    end = 0
    for i, line in enumerate(lines):
        if i and line.top - lines[i - 1].bottom > 2.6 * line.height:
            break
        places = [
            [n for n, z in enumerate(zones) if _overlaps(c.x0, c.x1, *z)]
            for c in line.cells
        ]
        filled = len({n for p in places for n in p})
        if any(not p for p in places) or (
            any(len(p) > 1 for p in places) and filled < max(3, 0.7 * len(zones))
        ):
            break
        if len({p[0] for p in places}) > 1:
            end = i + 1
        elif places[0][0] > 0 and end == i:
            end = i + 1  # a text that goes on
    if not any(len(ln.cells) > 1 for ln in lines[:end]):
        return [], lines
    found = _table(lines[:end], zones, sheet.number, sheet.rules, goes_on=True)
    found.grid.goes_on = True
    return ([found], lines[end:]) if _has_rows(found.grid.cells) else ([], lines)


def _aligned(lines: list[_Line], number: int, rules: list[tuple]) -> list[_Found]:
    found = []
    for start, end in _regions(lines):
        region = lines[start:end]
        zones = _zones(region)
        if len(zones) < 2:
            continue
        one = _table(region, zones, number, rules)
        cells = one.grid.cells
        title = _title(lines, region[0].top)
        if _is_prose(cells) or _is_list(cells) or _is_contents(cells, title):
            continue
        if not _has_rows(cells):
            continue
        one.grid.title = title
        one.grid.unit = _unit(lines, region[0].top)
        found.append(one)
    return found


def _table(
    region: list[_Line], zones: list, number: int, rules: list, goes_on: bool = False
) -> _Found:
    placed = [_placed(line, zones) for line in region]
    doubts: list[str] = []
    cells, covered = _joined_lines(
        region,
        [row for row, _ in placed],
        [cover for _, cover in placed],
        rules,
        doubts,
        least=1 if goes_on else 3,
    )
    grid = Grid(number, cells, covered, zones[0][0], zones[-1][1], doubts=doubts)
    grid.zones = [list(z) for z in zones]
    return _Found(grid, region[0].top)


def _has_rows(cells: list[list[str]]) -> bool:
    full = sum(1 for row in cells if sum(map(bool, row)) > 1)
    amounts = sum(1 for row in cells if _has_amount(row))
    # Texts that go on over several lines leave rows that aren't whole.
    rows = [r for r in cells if r[0] or sum(map(bool, r)) > 1 or amounts < 3]
    return full >= max(1, len(rows) * 0.6)


def _regions(lines: list[_Line]) -> list[tuple[int, int]]:
    """Runs of lines that have something in two places or more. A heading of one
    piece may stand between them, and so may the rest of a text that goes on."""
    regions = []
    i = 0
    while i < len(lines):
        if len(lines[i].cells) < 2:
            i += 1
            continue
        starts = [c.x0 for ln in lines[i : i + 40] for c in ln.cells[1:]]
        last, alone, j = i, 0, i + 1
        while j < len(lines) and alone < 2:
            line = lines[j]
            far = 2.6 * max(line.height, lines[j - 1].height)
            if line.top - lines[j - 1].bottom > far:
                break
            goes_on = _starts_at(line, starts)
            if not goes_on and _new_table(lines, i, j):
                break
            if len(line.cells) >= 2 or goes_on:
                last, alone = j, 0
            else:
                alone += 1
            j += 1
        rows = [ln for ln in lines[i : last + 1] if len(ln.cells) >= 2]
        if len(rows) >= 3:
            # A cell's text can start above the rest of its row.
            floor = regions[-1][1] if regions else 0
            while (
                i > floor
                and _starts_at(lines[i - 1], starts)
                and lines[i].top - lines[i - 1].bottom < 0.4 * lines[i].height
            ):
                i -= 1
            regions.append((i, last + 1))
        i = last + 1
    return regions


def _starts_at(line: _Line, starts: list[float]) -> bool:
    return len(line.cells) == 1 and any(abs(line.cells[0].x0 - x) < 3 for x in starts)


def _joined_lines(
    region: list[_Line],
    cells: list[list[str]],
    covered: list[list[str | None]],
    rules: list[tuple],
    doubts: list[str],
    least: int = 3,
) -> tuple[list[list[str]], list[list[str | None]]]:
    """Puts the lines of a text that goes on inside its cell back together."""
    blocks = _ruled_blocks(region, rules, least)
    if blocks is None or not _one_row_each(blocks, cells):
        blocks = _spaced_blocks(region, least)
    if blocks is None or not _one_row_each(blocks, cells):
        blocks = _hanging_blocks(region, cells)
        with_amount = sum(1 for row in cells if _has_amount(row))
        if any(not row[0] and not _has_amount(row) for row in cells[1:]) and (
            with_amount > 1
        ):
            doubts.append(UNSURE)
    first = next(
        (i for i, b in enumerate(blocks) if any(_has_amount(cells[r]) for r in b)), 1
    )
    rows, cover = [], []
    for i, block in enumerate(blocks):
        if i < first:  # names of columns: what covers what still matters
            rows += [cells[r] for r in block]
            cover += [covered[r] for r in block]
            continue
        rows.append(
            [
                " ".join(filter(None, texts))
                for texts in zip(*(cells[r] for r in block), strict=True)
            ]
        )
        cover.append(
            [
                None if text else c
                for text, c in zip(rows[-1], covered[block[0]], strict=True)
            ]
        )
    return rows, cover


UNSURE = (
    "Some texts take several lines, and nothing on the page shows which row each "
    "line belongs to. Compare them with the page."
)


def _has_amount(row: list[str]) -> bool:
    return any(_AMOUNT.fullmatch(v) and not _YEAR.fullmatch(v) for v in row[1:] if v)


def _ruled_blocks(
    region: list[_Line], rules: list[tuple], least: int
) -> list[list[int]] | None:
    """The lines between two rules are one row, if rules part the rows."""
    left = min(c.x0 for ln in region for c in ln.cells)
    right = max(c.x1 for ln in region for c in ln.cells)
    wide = [
        y for a, b, y in rules if min(b, right) - max(a, left) > 0.8 * (right - left)
    ]
    blocks: list[list[int]] = [[0]]
    for i, (before, line) in enumerate(itertools.pairwise(region), 1):
        low, high = (before.top + before.bottom) / 2, (line.top + line.bottom) / 2
        if any(low < y < high for y in wide):
            blocks.append([i])
        else:
            blocks[-1].append(i)
    return blocks if len(blocks) >= max(2, least) else None


def _spaced_blocks(region: list[_Line], least: int) -> list[list[int]] | None:
    """Lines close together are one row, if there is more space between the rows."""
    gaps = [b.top - a.bottom for a, b in itertools.pairwise(region)]
    ordered = sorted(max(0.0, g) for g in gaps)
    height = median(ln.height for ln in region)
    jump, limit = max(
        ((b - a, (a + b) / 2) for a, b in itertools.pairwise(ordered)), default=(0, 0)
    )
    if jump < 0.25 * height:
        close = least == 1 and ordered and ordered[-1] < 0.35 * height
        return [list(range(len(region)))] if close else None
    blocks: list[list[int]] = [[0]]
    for i, gap in enumerate(gaps, 1):
        if gap > limit:
            blocks.append([i])
        else:
            blocks[-1].append(i)
    return blocks if len(blocks) >= max(2, least) else None


def _one_row_each(blocks: list[list[int]], cells: list[list[str]]) -> bool:
    """Whether no block has two rows in it: two amounts under each other."""
    width = len(cells[0])
    if all(len(b) == 1 for b in blocks):
        return False
    values = [v for row in cells for v in row[1:] if v]
    amounts = any(_AMOUNT.fullmatch(v) for v in values)
    data = False
    for block in blocks:
        rows = [cells[r] for r in block]
        with_amount = [r for r in rows if _has_amount(r)]
        data = data or bool(with_amount)
        if len(with_amount) > 1:
            return False
        if data or not amounts:
            # Two labels, each with something behind it, are two rows.
            if sum(1 for r in rows if r[0] and any(r[1:])) > 1:
                return False
            if width == 2 and sum(1 for r in rows if r[0]) > 1:
                return False
    return True


def _hanging_blocks(region: list[_Line], cells: list[list[str]]) -> list[list[int]]:
    """A line with a text under a text and nothing in front goes on from the line
    above it."""
    blocks: list[list[int]] = [[0]]
    for i in range(1, len(cells)):
        row, before = cells[i], cells[blocks[-1][0]]
        filled = [c for c, v in enumerate(row) if v]
        goes_on = (
            len(row) > 2
            and len(filled) == 1
            and filled[0] > 0
            and before[0]
            and before[filled[0]]
            and not _AMOUNT.fullmatch(before[filled[0]])
            and not _AMOUNT.fullmatch(row[filled[0]])
            and _has_amount(before)
            and region[i].top - region[i - 1].bottom < region[i].height
        )
        if goes_on:
            blocks[-1].append(i)
        else:
            blocks.append([i])
    return blocks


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
            else:
                bridges.append((cell.x0, cell.x1))
    zones.sort()
    # Two "columns" that more rows write across than have apart are one.
    merged: list[list[float]] = []
    for zone in zones:
        if merged and (
            _written_across(region, bridges, merged[-1], zone)
            or _one_name(region, merged[-1], zone)
        ):
            merged[-1][1] = zone[1]
        else:
            merged.append(zone)
    return [(a, b) for a, b in merged]


def _one_name(region: list[_Line], left: list[float], right: list[float]) -> bool:
    """Whether the right "column" is no more than the end of a name: one word close
    to the one before it, with nothing under it."""
    inside = [
        (line, c)
        for line in region
        for c in line.cells
        if _overlaps(c.x0, c.x1, *right)
    ]
    if len(inside) != 1:
        return False
    line, cell = inside[0]
    if "piece" not in cell.words[0] or len(cell.text) > 3:
        return False  # only a scan parts a name, and an empty column has one too
    near = [c for c in line.cells if 0 <= cell.x0 - c.x1 < 1.2 * line.height]
    return bool(near) and _overlaps(near[0].x0, near[0].x1, *left)


def _written_across(
    region: list[_Line], bridges: list, left: list[float], right: list[float]
) -> bool:
    across = sum(1 for a, b in bridges if a < left[1] and b > right[0])
    apart = sum(
        1
        for line in region
        if any(_overlaps(c.x0, c.x1, *left) and c.x1 <= right[0] for c in line.cells)
        and any(_overlaps(c.x0, c.x1, *right) and c.x0 >= left[1] for c in line.cells)
    )
    return across > apart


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
    long = sum(1 for v in values if len(v.split()) > LONG)
    numbers = sum(1 for v in values if _AMOUNT.fullmatch(v))
    return long > 0.5 * len(values) and numbers < 0.25 * len(values)


def _is_list(cells: list[list[str]]) -> bool:
    """Numbered clauses, bullets, and terms with what they mean."""
    first = [next(filter(None, row), "") for row in cells]
    rest = [v for row in cells for v in list(filter(None, row))[1:]]
    amounts = sum(1 for v in rest if _AMOUNT.fullmatch(v))
    if not rest or amounts > 0.2 * len(rest):
        return False
    marks = sum(1 for v in first if _MARK.fullmatch(v))
    long = sum(1 for v in rest if len(v.split()) > LONG)
    if marks > 0.7 * len(first) and (len(cells[0]) == 2 or long > 0.4 * len(rest)):
        return True
    return len(cells[0]) == 2 and long > 0.5 * len(rest)


def _is_contents(cells: list[list[str]], title: str) -> bool:
    """A list of chapters with their pages."""
    ends = [" ".join(v for v in row if v).split() for row in cells]
    last = [e[-1].strip(".") for e in ends if len(e) > 1]
    pages = [int(e) for e in last if e.isdigit()]
    if len(pages) < 3 or len(pages) < 0.7 * len(ends):
        return False
    rising = sum(1 for a, b in itertools.pairwise(pages) if b >= a)
    if rising < 0.9 * (len(pages) - 1) or any(_has_amount(r[:-1]) for r in cells):
        return False
    sections = sum(
        1 for row in cells if _SECTION.match(" ".join(filter(None, row)) + " ")
    )
    return bool(_CONTENTS.search(title)) or sections > 0.5 * len(cells)


# --- Words and lines ---------------------------------------------------------


def _lines(words: list[dict]) -> list[_Line]:
    rows: list[list[dict]] = []
    words = sorted(words, key=lambda w: (w["top"] + w["bottom"]) / 2)
    middles = [(w["top"] + w["bottom"]) / 2 for w in words]
    for i, (word, middle) in enumerate(zip(words, middles, strict=True)):
        if rows:
            before = rows[-1]
            top = median(w["top"] for w in before)
            bottom = median(w["bottom"] for w in before)
            inside = (
                top + 0.2 * (bottom - top) <= middle <= bottom - 0.2 * (bottom - top)
            )
            # Where the next line starts, if the word belongs to this one.
            after = (top + bottom) / 2 + 0.8 * (bottom - top)
            below = middles[bisect_right(middles, after, lo=i) :][:1]
            if inside or _beside(word, before, top, bottom, *below):
                before.append(word)
                continue
        rows.append([word])
    lines = []
    for row in rows:
        row.sort(key=lambda w: w["x0"])
        height = median(w["bottom"] - w["top"] for w in row)
        cells = [_Cell([row[0]])]
        for word in row[1:]:
            # On a scan, words that were seen as one piece belong together.
            before = cells[-1].words[-1].get("piece")
            space = 1.3 if before is not None and before == word.get("piece") else 0.9
            least = max(4.0, space * height)
            if word.get("apart"):
                least = 0.25 * height
            if word["x0"] - cells[-1].x1 > least:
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


def _beside(
    word: dict, row: list[dict], top: float, bottom: float, below: float = inf
) -> bool:
    """Whether a word on a scan, whose place is less exact, is on the line after
    all: at half its height or more, and at a place where nothing is yet. Not when
    it is about as near to the next line: it can stand beside a text of two."""
    middle = (word["top"] + word["bottom"]) / 2
    if "piece" not in word or below - middle < 1.8 * (middle - (top + bottom) / 2):
        return False
    shared = min(word["bottom"], bottom) - max(word["top"], top)
    return shared >= 0.5 * min(word["bottom"] - word["top"], bottom - top) and not any(
        w["x0"] < word["x1"] and word["x0"] < w["x1"] for w in row
    )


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
