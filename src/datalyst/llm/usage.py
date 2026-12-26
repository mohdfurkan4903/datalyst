"""Counts the tokens of model calls, for the usage table on the AI model page."""

import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.outputs import Generation, LLMResult

from datalyst.core.models import LLMUsage

logger = logging.getLogger(__name__)


@dataclass
class Counted:
    purpose: str
    source_id: int | None = None
    calls: list[LLMUsage] = field(default_factory=list)


_counting: ContextVar[Counted | None] = ContextVar("llm_usage", default=None)


@contextmanager
def counted(
    purpose: str,
    record: Callable[[int | None, list[LLMUsage]], None],
    source_id: int | None = None,
) -> Iterator[Counted]:
    """Records every model call made inside, also when what they were for fails."""
    count = Counted(purpose, source_id)
    token = _counting.set(count)
    try:
        yield count
    finally:
        _counting.reset(token)
        if count.calls:
            try:
                record(count.source_id, count.calls)
            except Exception:
                # The answer is there: it is not lost over a statistic.
                logger.warning("Could not record AI usage", exc_info=True)


def first_generation(response: LLMResult) -> Generation | None:
    """None for an answer without any choices, which some servers give."""
    return next((each for part in response.generations for each in part), None)


class UsageCounter(BaseCallbackHandler):
    """Attach to a chat model with ``callbacks=[UsageCounter(label)]``."""

    raise_error = False
    run_inline = True

    def __init__(self, model: str) -> None:
        self._model = model
        self._started: dict[UUID, float] = {}

    def on_chat_model_start(self, *args: Any, run_id: UUID, **kwargs: Any) -> None:
        self._started[run_id] = time.perf_counter()

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **_: Any) -> None:
        self._started.pop(run_id, None)

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: Any) -> None:
        started = self._started.pop(run_id, None)
        count = _counting.get()
        if count is None:
            return
        generation = first_generation(response)
        message = getattr(generation, "message", None)
        usage = getattr(message, "usage_metadata", None) or {}
        reported = (response.llm_output or {}).get("token_usage") or {}
        count.calls.append(
            LLMUsage(
                purpose=count.purpose,
                model=self._model,
                input_tokens=usage.get("input_tokens") or reported.get("prompt_tokens"),
                output_tokens=usage.get("output_tokens")
                or reported.get("completion_tokens"),
                duration_ms=(
                    round((time.perf_counter() - started) * 1000) if started else None
                ),
            )
        )
