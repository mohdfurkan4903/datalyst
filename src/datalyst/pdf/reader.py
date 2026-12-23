"""Reads the tables of a PDF as drafts. Nothing is stored: a person checks them,
and only what they approve is uploaded, as a ``.pdf.json`` file."""

import json
import logging
import os
import re
import subprocess
import sys
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass, field
from pathlib import Path

from datalyst.core.exceptions import ConfigurationError, LLMError
from datalyst.pdf import ocr
from datalyst.pdf.drafts import DraftTable, amount, draft_tables
from datalyst.pdf.layout import Grid, Sheet, tables

logger = logging.getLogger(__name__)

MOST_PAGES = 100
MOST_SCANS = 30
SECONDS = 180
SCANS_AT_ONCE = 4
SCANS_IN_A_RUN = 3  # each run has its own time limit
# Each takes a processor core and memory: more wait for their turn.
_turns = threading.BoundedSemaphore(2)

SCANS_OFF = (
    "An admin can let the AI model read them: Advanced, Uploads, "
    '"Read scanned PDFs with the AI model".'
)
SCANNED = "Read from a scan. Compare the numbers with the page."
_REFUSED = {
    "password": "'{name}' is protected with a password. Enter it to read the file.",
    "wrong password": "That password doesn't open '{name}'.",
    "damaged": "Could not read '{name}' as a PDF. It may be damaged.",
    "no such page": "'{name}' doesn't have those pages.",
}

ReadPicture = Callable[[bytes, int], list[Grid]]


@dataclass
class PdfTables:
    page_count: int
    tables: list[DraftTable]
    # What was left out, and why.
    notes: list[str] = field(default_factory=list)
    # Pages scanned the wrong way round: how far to turn them clockwise.
    turns: dict[int, int] = field(default_factory=dict)


def read_pdf(
    path: Path,
    filename: str,
    password: str | None = None,
    pages: str | None = None,
    read_picture: ReadPicture | None = None,
    why_not: str = SCANS_OFF,
) -> PdfTables:
    """``read_picture`` turns a picture of a page into tables; without it scanned
    pages are only named in the notes, with ``why_not``."""
    first, last = page_range(pages)
    options = {"password": password, "first": first, "last": last, "most": MOST_PAGES}
    answer = json.loads(_run("sheets", path, filename, options))
    count = answer["page_count"]
    if answer["too_many"]:
        raise ConfigurationError(
            f"'{filename}' has {count} pages. Choose up to {MOST_PAGES} at a time, "
            "such as 12-40."
        )
    found = answer["pages"]
    scans = [p["number"] for p in found if p["kind"] == "scan"]
    if len(scans) > MOST_SCANS:
        raise ConfigurationError(
            f"'{filename}' has {len(scans)} scanned pages. Choose up to "
            f"{MOST_SCANS} at a time, such as {scans[0]}-{scans[MOST_SCANS - 1]}."
        )
    notes: list[str] = []
    sheets = {p["number"]: _sheet(p["sheet"]) for p in found if p["sheet"]}
    grids: list[Grid] = []
    by_model: list[int] = []
    if scans and read_picture is not None:
        grids, unread = _ask_the_model(path, filename, password, scans, read_picture)
        by_model = [n for n in scans if n not in unread]
        if unread:
            notes.append(
                f"{_pages(unread)} scanned, and the AI model could not read "
                f"{'it' if len(unread) == 1 else 'them'}. The model may be busy, or "
                "may not accept pictures."
            )
    # A table can also be pasted into a page as a picture.
    pasted = {p["number"]: p["pictures"] for p in found if p["pictures"]}
    # What another program recognised is often out of place: read here as well.
    recognised = {p["number"] for p in found if p["recognised"]}
    more = [*recognised, *(n for n in pasted if n not in recognised)]
    more = more[: MOST_SCANS - len(scans)]
    seen = _read_here(path, filename, password, sorted([*scans, *more]))
    if scans and not seen and (left := [n for n in scans if n not in by_model]):
        notes.append(f"{_pages(left)} scanned, so there is no text to read. {why_not}")
    hard = []
    extra: list[Grid] = []
    for number, page in seen.items():
        sheet = _sheet(page["sheet"])
        if number in by_model:
            _compare(grids, number, sheet)
        elif number in recognised:
            if page["score"] >= ocr.READABLE:
                sheets[number] = sheet
                recognised.discard(number)
                scans.append(number)
        elif number in pasted:
            extra += _in_pictures(sheet, pasted[number])
        else:
            sheets[number] = sheet
            if page["score"] < ocr.READABLE:
                hard.append(number)
    if hard:
        notes.append(f"{_pages(hard)} hard to read. {why_not}")
    own = tables([sheets[n] for n in sorted(sheets)])
    for grid in [*own, *extra]:
        if grid.page in recognised:
            grid.doubts.append(
                "This page is a scan whose text was recognised by another program. "
                "Compare the numbers with the page."
            )
        elif grid.page in scans or grid.page in pasted and grid in extra:
            _mark_scanned(grid, seen[grid.page]["sheet"])
    grids = sorted([*own, *extra, *grids], key=lambda g: g.page)  # keeps a page's order
    turns = {n: page["turn"] for n, page in seen.items() if page["turn"]}
    return PdfTables(count, draft_tables(grids, filename), notes, turns)


def _sheet(values: dict) -> Sheet:
    drawn = [Grid(**g) for g in values["drawn"]]
    return Sheet(**{**values, "drawn": drawn})


def _read_here(
    path: Path, filename: str, password: str | None, pages: list[int]
) -> dict[int, dict]:
    """What the pages say, read on this computer."""
    if not pages or not ocr.installed():
        return {}
    seen = {}
    for i in range(0, len(pages), SCANS_IN_A_RUN):
        options = {"password": password, "pages": pages[i : i + SCANS_IN_A_RUN]}
        answer = json.loads(_run("scans", path, filename, options))
        seen |= {page["number"]: page for page in answer["pages"]}
    return seen


def _in_pictures(sheet: Sheet, boxes: list) -> list[Grid]:
    """The tables inside the pictures on a page."""

    def inside(x: float, y: float) -> bool:
        return any(a <= x <= c and b <= y <= d for a, b, c, d in boxes)

    words = [
        w
        for w in sheet.words
        if inside((w["x0"] + w["x1"]) / 2, (w["top"] + w["bottom"]) / 2)
    ]
    drawn = [
        (grid, box)
        for grid, box in zip(sheet.drawn, sheet.boxes, strict=True)
        if inside((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
    ]
    sheet.words = words
    sheet.drawn, sheet.boxes = [g for g, _ in drawn], [b for _, b in drawn]
    return tables([sheet])


def _mark_scanned(grid: Grid, sheet: dict) -> None:
    grid.scanned = True
    grid.doubts.insert(0, SCANNED)
    texts = {v for row in grid.cells for v in row for v in v.split()}
    unsure = [w["text"] for w in sheet["words"] if w["score"] < ocr.SURE]
    if hard := [t for t in dict.fromkeys(unsure) if texts & set(t.split())]:
        shown = ", ".join(f'"{t[:30]}"' for t in hard[:5])
        grid.doubts.append(f"Hard to read: {shown}{' and more' if hard[5:] else ''}.")


def _compare(grids: list[Grid], number: int, sheet: Sheet) -> None:
    """Points out numbers the AI model gave that are not on the page as this
    computer reads it: a model can make up a number."""
    seen = "".join(re.sub(r"\D", "", w["text"]) + " " for w in sheet.words)
    for grid in grids:
        if grid.page != number:
            continue
        values = [v for row in grid.cells for v in row if amount(v)]
        odd = [v for v in values if re.sub(r"\D", "", v) not in seen]
        if odd:
            shown = ", ".join(f'"{v}"' for v in dict.fromkeys(odd[:5]))
            grid.doubts.append(
                f"Check {shown}{' and more' if odd[5:] else ''}: a second reading of "
                "the page did not find it."
            )


def page_picture(
    path: Path, filename: str, page: int, password: str | None, turn: int = 0
) -> bytes:
    """The page as a JPEG, turned so that its text is upright."""
    options = {"password": password, "page": page, "turn": turn}
    return _run("image", path, filename, options)


def page_range(text: str | None) -> tuple[int | None, int | None]:
    if not (text or "").strip():
        return None, None
    match = re.fullmatch(r"\s*(\d{1,6})\s*(?:[-–]\s*(\d{1,6})\s*)?", text)
    if match is None or int(match[1]) < 1 or int(match[2] or match[1]) < int(match[1]):
        raise ConfigurationError("Write the pages as 12 or 12-40.")
    return int(match[1]), int(match[2] or match[1])


def _ask_the_model(
    path: Path,
    filename: str,
    password: str | None,
    pages: list[int],
    read_picture: ReadPicture,
) -> tuple[list[Grid], list[int]]:
    """The tables, and the pages that could not be read: one bad page must not
    lose the others."""
    unread = []

    def read(page: int) -> list[Grid]:
        picture = page_picture(path, filename, page, password)
        try:
            return read_picture(picture, page)
        except LLMError as e:
            logger.warning("Page %s of a scanned PDF was not read: %s", page, e)
            unread.append(page)
            return []

    with ThreadPoolExecutor(SCANS_AT_ONCE) as pool:
        # The context carries the trace that the calls to the model belong to.
        waiting = [pool.submit(copy_context().run, read, page) for page in pages]
        try:
            return [g for one in waiting for g in one.result()], sorted(unread)
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            raise


def _run(command: str, path: Path, filename: str, options: dict) -> bytes:
    with _turns:
        try:
            done = subprocess.run(
                [sys.executable, "-m", "datalyst.pdf.worker", command, str(path)],
                input=json.dumps(options).encode(),
                capture_output=True,
                timeout=SECONDS,
                check=False,
                env=_harmless_environment(),
            )
        except subprocess.TimeoutExpired as e:
            raise ConfigurationError(
                f"'{filename}' took too long to read. Choose fewer pages."
            ) from e
    if done.returncode == 0:
        return done.stdout
    reason = "damaged"
    if done.returncode == 3:
        reason = json.loads(done.stdout)["refused"]
    else:
        # Only where it failed: the rest may hold what the file says.
        places = re.findall(
            r'File ".*?(\w+\.py)", line (\d+)', done.stderr.decode("utf-8", "replace")
        )
        logger.warning("Reading a PDF failed (%s) at %s", done.returncode, places[-1:])
    raise ConfigurationError(_REFUSED[reason].format(name=filename))


def _harmless_environment() -> dict[str, str]:
    """Without Datalyst's own settings and keys: a PDF that takes the process over
    finds none."""
    return {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("DATALYST")
        and not re.search(r"KEY|SECRET|TOKEN|PASSWORD|URL", name)
    }


def _pages(numbers: list[int]) -> str:
    """Such as: Page 3 is, or Pages 2-5 and 9 are."""
    runs: list[list[int]] = []
    for n in numbers:
        if runs and n == runs[-1][-1] + 1:
            runs[-1].append(n)
        else:
            runs.append([n])
    parts = [f"{r[0]}-{r[-1]}" if len(r) > 1 else str(r[0]) for r in runs]
    if len(numbers) == 1:
        return f"Page {parts[0]} is"
    listed = ", ".join(parts[:-1]) + (" and " if len(parts) > 1 else "") + parts[-1]
    return f"Pages {listed} are"
