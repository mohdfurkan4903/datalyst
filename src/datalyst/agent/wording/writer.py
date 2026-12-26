import logging
import time
from datetime import date

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
)

from datalyst import telemetry
from datalyst.agent.model_call import ask_model
from datalyst.agent.wording.checking import Sources, problem_with
from datalyst.agent.wording.facts import facts_about
from datalyst.agent.wording.prompt import (
    RETRY_PROMPT,
    WORDING_PROMPT,
    render_request,
)
from datalyst.agent.wording.shown_rows import show_notes, show_rows
from datalyst.core.exceptions import LLMError, LLMRateLimitedError
from datalyst.core.models import DataSchema, QueryResult

logger = logging.getLogger(__name__)

STEP = "put_in_words"
LONGEST_QUERY = 2000
# Someone waits for the answer: a slow model doesn't get a second try.
SECONDS_FOR_A_RETRY = 8
SECONDS_OF_A_HICCUP = 3


class AnswerWriter:
    """Sends the rows of an answer to the model to put them in words. The rows are the
    answer, so without a good text there is none, and never an error."""

    def __init__(self, llm: BaseChatModel) -> None:
        self._llm = llm

    def write(
        self, question: str, query: str, result: QueryResult, catalog: DataSchema
    ) -> str | None:
        if not result.rows:
            return None
        with telemetry.step(STEP) as span:
            try:
                return self._write(question, query, result, catalog)
            except LLMError as e:
                reason = str(e)
            except Exception as e:  # whatever odd data did, there is an answer
                logger.exception("An answer could not be put in words")
                reason = type(e).__name__
            telemetry.fail(span, f"The answer has no text: {reason}")
            return None

    def _write(
        self, question: str, query: str, result: QueryResult, catalog: DataSchema
    ) -> str | None:
        notes, rows = show_notes(catalog, query), show_rows(result)
        today = date.today()
        facts = facts_about(result, query, today)
        request = render_request(
            question, query[:LONGEST_QUERY], notes, rows, facts, today
        )
        sources = Sources(
            texts=[question, notes, rows, *facts, today.isoformat()],
            query=query,
            row_count=len(result.rows),
        )
        messages: list[BaseMessage] = [
            SystemMessage(WORDING_PROMPT),
            HumanMessage(request),
        ]
        started = time.monotonic()
        text = self._ask(messages)
        problem = problem_with(text, sources)
        if problem and time.monotonic() - started < SECONDS_FOR_A_RETRY:
            messages += [AIMessage(text or "-")]
            messages += [HumanMessage(RETRY_PROMPT.format(problem=problem))]
            text = self._ask(messages)
            problem = problem_with(text, sources)
        if problem:
            logger.info("An answer is shown without a text. %s", problem)
            return None
        return text

    def _ask(self, messages: list[BaseMessage]) -> str:
        """A provider that is briefly overloaded says so at once: try again."""
        started = time.monotonic()
        try:
            return _tidy(ask_model(self._llm, messages))
        except LLMRateLimitedError:
            raise
        except LLMError:
            if time.monotonic() - started > SECONDS_OF_A_HICCUP:
                raise
            return _tidy(ask_model(self._llm, messages))


def _tidy(reply: str) -> str:
    """One paragraph without the marks of Markdown that models add anyway."""
    text = " ".join(reply.replace("**", "").replace("`", "").split())
    if len(text) > 1 and text[0] == text[-1] == '"':
        text = text[1:-1]
    return text
