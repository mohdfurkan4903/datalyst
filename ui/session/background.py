import logging
import threading
from collections.abc import Callable
from concurrent.futures import Future
from typing import Any

from ui.client import FALLBACK_MESSAGE, ApiError

logger = logging.getLogger(__name__)


def in_background(action: Callable[[], Any]) -> Future:
    """Start something slow that must outlive this run: anything the user clicks or
    sends meanwhile stops the run. ``action`` may not use Streamlit. What goes wrong
    is always an ApiError."""
    future: Future = Future()

    def work() -> None:
        try:
            future.set_result(action())
        except ApiError as error:
            future.set_exception(error)
        except Exception:
            logger.exception("A request to the server failed")
            future.set_exception(ApiError(0, FALLBACK_MESSAGE))

    threading.Thread(target=work, daemon=True).start()
    return future
