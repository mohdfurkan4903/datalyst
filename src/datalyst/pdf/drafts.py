"""Turns what was found on the pages into tables a person can check: one header,
continued pages joined, and amounts written so that they are read as numbers."""

import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from datalyst.connectors.files.importer import column_names, table_name
from datalyst.pdf.layout import ABOVE, LEFT, UNIT, Grid

MOST_HEADER_ROWS = 4
NUMERIC_SHARE = 0.6
_SYMBOL = r"[$€£¥₹]|USD|EUR|GBP|INR|Rs\.?"
_DIGITS = r"\d[\d.,' \u00a0\u202f]*|\.\d+"
_AMOUNT = re.compile(
    rf"(?P<open>\()?\s*(?P<sign>[-+−–])?\s*(?P<symbol>{_SYMBOL})?\s*(?P<open2>\()?\s*"
    rf"(?P<sign2>[-+−–])?\s*(?P<digits>{_DIGITS})\s*(?P<percent>%)?\s*"
    rf"(?P<after>{_SYMBOL})?\s*(?P<minus>-)?\s*(?P<close>\))?\s*(?P<percent2>%)?"
)
_YEAR = re.compile(r"(FY\s?)?(19|20)\d{2}([-/]\d{2,4})?")
_WHEN = re.compile(
    r"\d{1,4}[/.-]\d{1,2}([/.-]\d{2,4})?|\d{1,2}:\d{2}(:\d{2})?\s?([ap]\.?m\.?)?",
    re.IGNORECASE,
)
_INDIAN = re.compile(r"\d{1,2}(,\d{2})+,\d{3}(\.\d+)?")
_SPACED = re.compile(r"\d{1,3}([ '\u00a0\u202f]\d{3})+([.,]\d+)?")
_PLAIN = re.compile(r"[\d.,]+")
_NOTHING = frozenset({"-", "–", "—", "−", "- -", "--", "n/a", "na", "n.a.", "nil"})
_ZERO = frozenset({"nil"})


@dataclass
class DraftTable:
    name: str
    title: str
    pages: list[int]
    columns: list[str]
    rows: list[list[str]]
    # What the file says it is: kept with the table, for the AI model to read.
    about: str = ""
    scanned: bool = False
    # What to look at before trusting the table.
    doubts: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class _Table:
    grid: Grid
    pages: list[int]
    columns: list[str]
    rows: list[list[str]]
    has_header: bool
    doubts: list[str]
    kept: list[int]  # which of the grid's columns have something in them


def draft_tables(grids: Sequence[Grid], filename: str) -> list[DraftTable]:
    tables: list[_Table] = []
    for grid in grids:
        table = _split(grid)
        if table is None:
            continue
        if tables and grid.goes_on:
            table = _fitted(tables[-1], table)
        if tables and _continues(tables[-1], table):
            _join(tables[-1], table)
        else:
            tables.append(table)
    drafts, names = [], set()
    for table in tables:
        if table.grid.scanned:
            _leave_out_empty(table)
        columns, rows, doubts = _finish(table)
        if not rows:
            continue
        name = _name(table, filename, len(tables), names)
        names.add(name)
        drafts.append(
            DraftTable(
                name=name,
                title=table.grid.title,
                pages=table.pages,
                columns=columns,
                rows=rows,
                about=_about(table, filename),
                scanned=table.grid.scanned,
                doubts=doubts,
            )
        )
    return drafts


def _leave_out_empty(table: _Table) -> None:
    """A stroke on a scan that was taken for a line leaves a column with nothing in
    it and no name of its own. Seen on all pages: one can be empty on the last."""
    names = table.columns
    keep = [
        c
        for c, name in enumerate(names)
        if any(row[c] for row in table.rows)
        or (name and (c == 0 or name != names[c - 1]))
    ]
    if 1 < len(keep) < len(names):
        lost = {name for c, name in enumerate(names) if name and c not in keep}
        table.doubts += [
            f'A column under "{name}" has nothing in it, and was left out.'
            for name in sorted(lost)
        ]
        table.columns = [names[c] for c in keep]
        table.rows = [[row[c] for c in keep] for row in table.rows]


def amount(text: str) -> str | None:
    """An amount as the importer reads it: (1,234) is -1,234. None if it isn't one."""
    match = _AMOUNT.fullmatch(text.strip())
    if match is None:
        return None
    digits = match["digits"].strip()
    if _INDIAN.fullmatch(digits):
        digits = digits.replace(",", "")
    elif _SPACED.fullmatch(digits):
        digits = re.sub(r"[ '\u00a0\u202f]", "", digits)
    elif not _PLAIN.fullmatch(digits):
        return None
    signs = {match["sign"], match["sign2"], match["minus"]} - {None, "+"}
    opened = bool(match["open"] or match["open2"])
    if opened != bool(match["close"]):
        return None
    symbol = match["symbol"] or match["after"] or ""
    symbol = symbol if len(symbol) == 1 else ""
    percent = "%" if match["percent"] or match["percent2"] else ""
    return f"{'-' if signs or opened else ''}{symbol}{digits}{percent}"


# --- The header --------------------------------------------------------------


def _split(grid: Grid) -> _Table | None:
    cells = [list(row) for row in grid.cells]
    covered = [list(row) for row in grid.covered]
    # A title written across the whole table is not a row of names.
    while (
        grid.header_rows is None
        and len(cells) > 2
        and len([v for v in cells[0] if v]) == 1
        and covered[0].count(LEFT) >= len(cells[0]) - 1
    ):
        grid.title = grid.title or next(v for v in cells[0] if v)
        cells, covered = cells[1:], covered[1:]
    cells, covered, columns_kept = _joined_symbols(cells, covered, grid.goes_on)
    kept = [i for i, row in enumerate(cells) if any(row)]
    cells, covered = [cells[i] for i in kept], [covered[i] for i in kept]
    if not cells or len(cells[0]) < 2:
        return None
    if _is_form(cells) and not grid.header_rows:
        rows = [[row[0].rstrip(": "), row[1]] for row in cells]
        return _Table(
            grid, [grid.page], ["field", "value"], rows, True, list(grid.doubts), [0, 1]
        )
    header = grid.header_rows
    if header is None:
        header = _header_rows(cells, covered)
    columns = _titles(cells[:header], covered[:header], len(cells[0]))
    rows = _joined_labels(_filled_down(cells[header:], covered[header:]))
    return _Table(
        grid, [grid.page], columns, rows, header > 0, list(grid.doubts), columns_kept
    )


def _is_form(cells: list[list[str]]) -> bool:
    """Whether it is a list such as "Name: Jane Doe", which has no header."""
    labels = [row[0] for row in cells if row[0]]
    named = sum(1 for v in labels if v.endswith(":"))
    return len(cells[0]) == 2 and named > 0.7 * len(cells) and cells[0][0].endswith(":")


def _joined_symbols(
    cells: list[list[str]], covered: list[list[str | None]], goes_on: bool
) -> tuple[list[list[str]], list[list[str | None]], list[int]]:
    """Reports set the currency, a closing bracket or % apart from the number:
    puts them back, and leaves out columns that stay empty."""
    width = len(cells[0])
    symbol = re.compile(rf"\(?\s*({_SYMBOL})\s*\(?|\(")
    closing = re.compile(r"\)?\s*%?\s*\)?")
    for c in range(width):
        column = [row[c] for row in cells]
        numbers = [v for v in column if v]
        if not numbers:
            continue
        lone = [v for v in numbers if symbol.fullmatch(v)]
        if c + 1 < width and len(lone) >= NUMERIC_SHARE * len(numbers):
            for row in cells:
                if symbol.fullmatch(row[c] or "") and row[c + 1]:
                    row[c], row[c + 1] = "", f"{row[c]}{row[c + 1]}"
        ends = [v for v in numbers if closing.fullmatch(v)]
        if c and len(ends) >= NUMERIC_SHARE * len(numbers):
            for row in cells:
                if row[c] and closing.fullmatch(row[c]) and row[c - 1]:
                    row[c - 1], row[c] = f"{row[c - 1]}{row[c]}", ""
    keep = [c for c in range(width) if goes_on or any(row[c] for row in cells)]
    return (
        [[row[c] for c in keep] for row in cells],
        [[row[c] for c in keep] for row in covered],
        keep,
    )


def _header_rows(cells: list[list[str]], covered: list[list[str | None]]) -> int:
    width = len(cells[0])

    def is_data(row: list[str]) -> bool:
        return any(amount(v) and not _YEAR.fullmatch(v) for v in row if v)

    if is_data(cells[0]) or _dated(cells):
        return 0
    header = 0
    complete = False
    for row, cover in zip(cells, covered, strict=True):
        filled = [bool(v) for v in row]
        if header and (is_data(row) or header == MOST_HEADER_ROWS):
            break
        if header and filled[0] and not any(filled[1:]) and LEFT not in cover:
            break  # a heading of a group of rows
        if complete and (filled[0] or all(filled[1:])):
            break
        header += 1
        complete = complete or sum(filled[1:]) == width - 1
    if header == len(cells):
        return 1
    if header > 1 and not complete and not any(is_data(row) for row in cells):
        return 1  # only text: nothing shows where names end
    return header


def _dated(cells: list[list[str]]) -> bool:
    """Whether the first row starts the data: a date or a time above others."""
    return any(
        all(_WHEN.fullmatch(v) for v in column[:3])
        for column in zip(*cells, strict=True)
        if len(column) > 2
    )


def _titles(
    header: list[list[str]], covered: list[list[str | None]], width: int
) -> list[str]:
    parts: list[list[str]] = [[] for _ in range(width)]
    for row, cover in zip(header, covered, strict=True):
        for c in range(width):
            text = row[c]
            if not text and cover[c] == LEFT:
                back = c
                while back and not row[back] and cover[back] == LEFT:
                    back -= 1
                text = row[back]
            if text and text not in parts[c]:
                parts[c].append(text)
    return [" ".join(p) for p in parts]


# --- The rows ----------------------------------------------------------------


def _filled_down(
    rows: list[list[str]], covered: list[list[str | None]]
) -> list[list[str]]:
    """A cell merged over several rows counts for each of them."""
    for i, row in enumerate(rows):
        for c, side in enumerate(covered[i]):
            if i and side == ABOVE and not row[c]:
                row[c] = rows[i - 1][c]
    return rows


def _joined_labels(rows: list[list[str]]) -> list[list[str]]:
    """A label that goes on in the next line belongs to that line's numbers."""
    joined: list[list[str]] = []
    for row in rows:
        before = joined[-1] if joined else None
        if (
            before
            and before[0]
            and not any(before[1:])
            and not before[0].endswith(":")
            and row[0][:1].islower()
        ):
            joined[-1] = [f"{before[0]} {row[0]}", *row[1:]]
        else:
            joined.append(row)
    return joined


def _fitted(before: _Table, table: _Table) -> _Table:
    """The rows of the next page with the columns of the table they belong to: a
    column can be empty on one page only, and a row of texts is not a header."""
    names = [table.columns[c] for c in before.kept if c < len(table.columns)]
    if table.has_header and [n.lower() for n in names] != [
        c.lower() for c in before.columns
    ]:
        table = _split(replace(table.grid, header_rows=0)) or table
    width = len(table.columns)
    if before.kept == table.kept or max(before.kept) >= width:
        return table
    new = [
        c
        for c in range(width)
        if c not in before.kept and any(r[c] for r in table.rows)
    ]
    kept = sorted([*before.kept, *new])

    def widened(row: list[str]) -> list[str]:
        values = dict(zip(before.kept, row, strict=True))
        return [values.get(c, "") for c in kept]

    if new:
        before.columns = widened(before.columns)
        before.rows = [widened(row) for row in before.rows]
        before.kept = kept
    table.columns = [table.columns[c] for c in kept]
    table.rows = [[row[c] for c in kept] for row in table.rows]
    table.kept = kept
    return table


def _continues(before: _Table, table: _Table) -> bool:
    a, b = before.grid, table.grid
    if b.page != before.pages[-1] + 1 or not (b.first and a.last):
        return False
    if len(before.columns) != len(table.columns) or a.scanned != b.scanned:
        return False
    if table.has_header:
        return [c.lower() for c in table.columns] == [c.lower() for c in before.columns]
    return a.scanned or (abs(a.left - b.left) < 25 and abs(a.right - b.right) < 25)


def _join(before: _Table, table: _Table) -> None:
    rows = table.rows
    if before.rows and rows and (whole := _over_the_break(before.rows[-1], rows[0])):
        before.rows[-1:], rows = [whole], rows[1:]
    before.rows += rows
    before.pages += table.pages
    before.grid.last = table.grid.last
    before.doubts += table.doubts


def _over_the_break(last: list[str], first: list[str]) -> list[str] | None:
    """The whole row, when the page ended in the middle of it: one part of it is
    without its label and has nothing but text."""
    if len(last) < 3 or bool(last[0]) == bool(first[0]):
        return None
    part = first if last[0] else last
    if any(amount(v) for v in part if v) or not all(
        a and b for a, b in zip(last, first, strict=True) if (a if part is last else b)
    ):
        return None
    return [" ".join(filter(None, pair)) for pair in zip(last, first, strict=True)]


def _finish(table: _Table) -> tuple[list[str], list[list[str]], list[str]]:
    doubts = list(dict.fromkeys(table.doubts))
    names = [c.lower() for c in table.columns]
    rows = [r for r in table.rows if any(r) and [v.lower() for v in r] != names]
    if not table.has_header:
        doubts.append("No column names were found. Type them in.")
    titles = [c or f"column {i}" for i, c in enumerate(table.columns, 1)]
    if table.has_header and not table.columns[0]:
        titles[0] = "item"
    columns = column_names(titles)
    for c, name in enumerate(columns):
        if table.grid.scanned:
            doubts += _misread_symbols(rows, c, name)
            doubts += _separators(rows, c, name)
        doubts += _numbers(rows, c, name)
    return columns, rows, doubts


def _numbers(rows: list[list[str]], c: int, name: str) -> list[str]:
    """Makes a column of amounts readable as numbers, and says what isn't one."""
    values = [r[c] for r in rows if r[c] and r[c].lower() not in _NOTHING]
    read = [amount(v) for v in values]
    good = [v for v in read if v is not None]
    if not values or len(good) < NUMERIC_SHARE * len(values):
        return []
    percents = sum(1 for v in good if v.endswith("%"))
    # Where most are shares, one without % is a misread one, not an amount.
    mixed = 0 < percents < 0.5 * len(good)
    for row in rows:
        text = row[c]
        if text.lower() in _NOTHING:
            row[c] = "0" if text.lower() in _ZERO else ""
        elif (number := amount(text)) is not None:
            if mixed and number.endswith("%"):
                # In a column of amounts, the label has to say this one is a share.
                number = number[:-1]
                if c and row[0] and "%" not in row[0]:
                    row[0] = f"{row[0]} (%)"
            row[c] = number
    odd = [v for v, number in zip(values, read, strict=True) if number is None]
    if not odd:
        return []
    shown = ", ".join(f'"{v[:30]}"' for v in dict.fromkeys(odd[:3]))
    more = " and others" if len(odd) > 3 else ""
    return [
        (
            f"{name}: {shown}{more} can't be read as a number. Correct it, or the whole "
            "column is kept as text."
        )
    ]


def _misread_symbols(rows: list[list[str]], c: int, name: str) -> list[str]:
    """A $ is read as an S, and a % as an 8 or not at all. The first can be put
    right; what the second was can only be seen on the page."""
    values = [r[c] for r in rows if r[c]]
    for row in rows:
        if re.fullmatch(r"\(?-?S\d[\d,]*(\.\d+)?\)?", row[c]):
            row[c] = row[c].replace("S", "$")
    values = [r[c] for r in rows if r[c]]
    doubts = []
    for sign, marked in (
        ("%", [v for v in values if v.endswith("%")]),
        ("currency", [v for v in values if re.search(r"[$€£¥₹]", v)]),
    ):
        odd = [v for v in values if v not in marked and amount(v)]
        if not odd or len(marked) < 0.3 * len(values):
            continue
        shown = ", ".join(f'"{v}"' for v in dict.fromkeys(odd[:8]))
        doubts.append(
            f"{name}: {shown}{' and more' if odd[8:] else ''} may have lost a {sign} "
            "sign, or have it read as a digit. Correct them."
        )
    return doubts


def _separators(rows: list[list[str]], c: int, name: str) -> list[str]:
    """On a poor scan a comma looks like a dot, which makes 1,200 a 1.2."""
    doubts = _put_right(rows, c, name) + _lost_dots(rows, c, name)
    values = [r[c] for r in rows if r[c]]
    dots = [v for v in values if re.search(r"\d\.\d{3}$", v.strip("$€£¥₹%() "))]
    if not dots or len(dots) == len(values) > 3:
        return doubts
    return [
        *doubts,
        f'{name}: "{dots[0]}" has a dot where a comma may belong. Check the column.',
    ]


def _put_right(rows: list[list[str]], c: int, name: str) -> list[str]:
    """91.653.20 can only be 91,653.20 in a column of such amounts."""
    around = r"([-+(]?\s*(?:%s)?\s*[-+]?)%s(\s*(?:%s)?\s*\)?)"

    def amounts(digits: str) -> re.Pattern[str]:
        return re.compile(around % (_SYMBOL, f"({digits})", _SYMBOL))

    ways = {
        ",.": amounts(r"\d{1,3}(?:,\d{3})+\.\d{2}"),
        ".,": amounts(r"\d{1,3}(?:\.\d{3})+,\d{2}"),
    }
    used = [
        (sum(1 for r in rows if way.fullmatch(r[c])), marks)
        for marks, way in ways.items()
    ]
    (few, _), (many, marks) = sorted(used)
    if few or many < 3:
        return []
    # 100-250.00 can be from 100 to 250, but not in brackets.
    mixed = amounts(r"[1-9]\d{0,2}(?:[.,]\d{3})+[.,]\d{2}")
    negative = re.compile(r"(\()([1-9]\d{0,2}(?:[.,-]\d{3})+[.,]\d{2})(\))")
    changed = []
    for row in rows:
        match = mixed.fullmatch(row[c]) or negative.fullmatch(row[c])
        if match is None or ways[marks].fullmatch(row[c]) or _address(match[2]):
            continue
        whole = re.sub(r"[.,-]", marks[0], match[2][:-3])
        right = f"{whole}{marks[1]}{match[2][-2:]}"
        changed.append(f'"{match[2]}" as "{right}"')
        row[c] = f"{match[1]}{right}{match[3]}"
    if not changed:
        return []
    return [f"{name}: read {', '.join(changed)}, like the rest."]


def _address(text: str) -> bool:
    """Whether it could be the number of a computer, such as 192.168.100.10."""
    parts = text.split(".")
    return len(parts) == 4 and all(p.isdigit() and int(p) < 256 for p in parts)


def _lost_dots(rows: list[list[str]], c: int, name: str) -> list[str]:
    """In a column with the same number of decimals everywhere, one without any."""
    values = [r[c] for r in rows if re.search(r"\d", r[c])]
    ends = [re.search(r"[.,](\d+)\D*$", v) for v in values]
    decimals = [len(m[1]) for m in ends if m]
    usual = max(set(decimals), key=decimals.count) if decimals else 0
    if len(values) < 5 or decimals.count(usual) < 0.7 * len(values):
        return []
    odd = [
        v
        for v, end in zip(values, ends, strict=True)
        if end is None and len(re.sub(r"\D", "", v)) > usual
    ]
    # In 1,200 the comma parts thousands.
    if not odd or usual == 3 and not any(re.search(r"\.\d{3}\D*$", v) for v in values):
        return []
    shown = ", ".join(f'"{v}"' for v in dict.fromkeys(odd[:8]))
    return [
        (
            f"{name}: {shown}{' and more' if odd[8:] else ''} may have lost the decimal "
            "point. Correct them."
        )
    ]


def _about(table: _Table, filename: str) -> str:
    grid, pages = table.grid, table.pages
    where = f"page {pages[0]}" if len(pages) == 1 else f"pages {pages[0]}-{pages[-1]}"
    title = f"{grid.title}. " if grid.title else ""
    unit = grid.unit or next((c for c in table.columns if UNIT.search(c)), "")
    amounts = f" Amounts: {unit}." if unit else ""
    return f"{title}From {filename}, {where}.{amounts}"


def _name(table: _Table, filename: str, count: int, taken: set[str]) -> str:
    stem = Path(filename).stem
    name = table_name(f"{stem}.pdf")
    if count > 1:
        title = table.grid.title
        name = (
            table_name(f"{title}.pdf")
            if title
            else table_name(f"{stem} page {table.pages[0]}.pdf")
        )
    unique, number = name, 1
    while unique in taken:
        number += 1
        unique = f"{name[:58]}_{number}"
    return unique
