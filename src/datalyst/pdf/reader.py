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
from datalyst.pdf.drafts import DraftTable, draft_tables
from datalyst.pdf.layout import Grid

logger = logging.getLogger(__name__)

MOST_PAGES = 100
MOST_SCANS = 30
SECONDS = 180
SCANS_AT_ONCE = 4
# Each takes a processor core and memory: more wait for their turn.
_turns = threading.BoundedSemaphore(2)

SCANS_OFF = (
    "An admin can let the AI model read them: Advanced, Uploads, "
    '"Read scanned PDFs with the AI model".'
)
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
    answer = json.loads(_run("tables", path, filename, options))
    count = answer["page_count"]
    if answer["too_many"]:
        raise ConfigurationError(
            f"'{filename}' has {count} pages. Choose up to {MOST_PAGES} at a time, "
            "such as 12-40."
        )
    grids = [Grid(**g) for page in answer["pages"] for g in page["tables"]]
    scans = [p["number"] for p in answer["pages"] if p["kind"] == "scan"]
    recognised = {p["number"] for p in answer["pages"] if p["recognised"]}
    for grid in grids:
        if grid.page in recognised:
            grid.doubts.append(
                "This page is a scan whose text was recognised by another program. "
                "Compare the numbers with the page."
            )
    notes = []
    if scans and read_picture is None:
        notes.append(f"{_pages(scans)} scanned, so there is no text to read. {why_not}")
    elif scans:
        if len(scans) > MOST_SCANS:
            raise ConfigurationError(
                f"'{filename}' has {len(scans)} scanned pages. Choose up to "
                f"{MOST_SCANS} at a time, such as {scans[0]}-{scans[MOST_SCANS - 1]}."
            )
        more, unread = _read_scans(path, filename, password, scans, read_picture)
        grids += more
        if unread:
            notes.append(
                f"{_pages(unread)} scanned, and the AI model could not read "
                f"{'it' if len(unread) == 1 else 'them'}. The model may be busy, or "
                "may not accept pictures."
            )
        grids.sort(key=lambda g: g.page)  # keeps the order within a page
    return PdfTables(count, draft_tables(grids, filename), notes)


def page_picture(path: Path, filename: str, page: int, password: str | None) -> bytes:
    """The page as a JPEG, turned so that its text is upright."""
    return _run("image", path, filename, {"password": password, "page": page})


def page_range(text: str | None) -> tuple[int | None, int | None]:
    if not (text or "").strip():
        return None, None
    match = re.fullmatch(r"\s*(\d{1,6})\s*(?:[-–]\s*(\d{1,6})\s*)?", text)
    if match is None or int(match[1]) < 1 or int(match[2] or match[1]) < int(match[1]):
        raise ConfigurationError("Write the pages as 12 or 12-40.")
    return int(match[1]), int(match[2] or match[1])


def _read_scans(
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
