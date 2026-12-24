import logging
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context

from datalyst.core.exceptions import LLMError
from datalyst.pdf.page_content import Grid
from datalyst.pdf.worker_client import PdfFile

logger = logging.getLogger(__name__)

SCANS_AT_ONCE = 4

ReadPicture = Callable[[bytes, int], list[Grid]]


def read_scans_with_ai(
    file: PdfFile, numbers: Sequence[int], read_picture: ReadPicture
) -> tuple[list[Grid], list[int]]:
    """Returns the tables, and the pages that could not be read: one bad page must not lose
    the others."""
    unread = []

    def read(number: int) -> list[Grid]:
        picture = file.page_picture(number)
        try:
            return read_picture(picture, number)
        except LLMError as e:
            logger.warning("Page %s of a scanned PDF was not read: %s", number, e)
            unread.append(number)
            return []

    with ThreadPoolExecutor(SCANS_AT_ONCE) as pool:
        # WARNING: without the context, the calls are not counted, and are missing in the trace.
        page_results = [
            pool.submit(copy_context().run, read, number) for number in numbers
        ]
        try:
            grids = [grid for page in page_results for grid in page.result()]
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            raise
    return grids, sorted(unread)
