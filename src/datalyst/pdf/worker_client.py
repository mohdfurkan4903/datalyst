import json
import logging
import subprocess
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from datalyst.core import isolated
from datalyst.core.exceptions import ConfigurationError
from datalyst.pdf.page_content import ScannedPage, TextPage
from datalyst.pdf.page_numbers import PageRange
from datalyst.pdf.scan.confidence import is_scan_reading_installed

logger = logging.getLogger(__name__)

MOST_SECONDS = 180
# WARNING: each worker takes a processor core and up to 4 GB of memory.
MOST_WORKERS_AT_ONCE = 2
SCANS_PER_RUN = 3
_worker_slots = threading.BoundedSemaphore(MOST_WORKERS_AT_ONCE)

_REFUSALS = {
    "password": "'{name}' is protected with a password. Enter it to read the file.",
    "wrong password": "That password doesn't open '{name}'.",
    "damaged": "Could not read '{name}' as a PDF. It may be damaged.",
    "no such page": "'{name}' doesn't have those pages.",
}


@dataclass(frozen=True)
class PdfFile:
    """Every method opens the file in a separate, locked process."""

    path: Path
    filename: str
    password: str | None = None

    def read_text_pages(
        self, page_range: PageRange, most_pages: int
    ) -> tuple[int, list[TextPage] | None]:
        """The number of pages in the file, and the pages. None if they are too many."""
        first, last = page_range
        answer = self._ask(
            "read-text", {"first": first, "last": last, "most_pages": most_pages}
        )
        if answer["pages"] is None:
            return answer["page_count"], None
        pages = [TextPage.from_dict(page) for page in answer["pages"]]
        return answer["page_count"], pages

    def read_scanned_pages(self, numbers: Sequence[int]) -> dict[int, ScannedPage]:
        """Empty if the libraries for it are not installed."""
        if not is_scan_reading_installed():
            return {}
        # Every run has its own time limit.
        runs = [
            numbers[i : i + SCANS_PER_RUN]
            for i in range(0, len(numbers), SCANS_PER_RUN)
        ]
        pages = [
            ScannedPage.from_dict(page)
            for run in runs
            for page in self._ask("read-scans", {"numbers": run})["pages"]
        ]
        return {page.content.number: page for page in pages}

    def page_picture(self, number: int, turn: int = 0) -> bytes:
        """A JPEG, turned so that the text is upright, and then by ``turn`` degrees."""
        return self._run("draw-page", {"number": number, "turn": turn})

    def _ask(self, command: str, options: dict[str, Any]) -> dict[str, Any]:
        return json.loads(self._run(command, options))

    def _run(self, command: str, options: dict[str, Any]) -> bytes:
        options = {**options, "password": self.password}
        with _worker_slots:
            try:
                result = isolated.run(
                    "datalyst.pdf.worker",
                    [command, str(self.path)],
                    options,
                    MOST_SECONDS,
                )
            except subprocess.TimeoutExpired as e:
                raise ConfigurationError(
                    f"'{self.filename}' took too long to read. Choose fewer pages."
                ) from e
        if result.returncode != 0:
            raise ConfigurationError(_refusal_reason(result).format(name=self.filename))
        return result.stdout


def _refusal_reason(result: subprocess.CompletedProcess[bytes]) -> str:
    if result.returncode == isolated.REFUSED:
        return _REFUSALS[json.loads(result.stdout)["refused"]]
    where = isolated.places(result.stderr)[-1:]
    logger.warning("Reading a PDF failed (%s) at %s", result.returncode, where)
    return _REFUSALS["damaged"]
