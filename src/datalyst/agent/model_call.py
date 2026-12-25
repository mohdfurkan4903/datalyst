from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage

from datalyst.core.exceptions import LLMError, LLMRateLimitedError
from datalyst.llm.messages import message_text

TOO_MANY_REQUESTS = 429


def ask_model(llm: BaseChatModel, messages: list[BaseMessage]) -> str:
    try:
        reply = llm.invoke(messages)
    except Exception as e:
        if _is_rate_limit(e):
            raise LLMRateLimitedError(f"LLM rate limited: {e}") from e
        raise LLMError(f"LLM call failed: {e}") from e
    return message_text(reply)


def _is_rate_limit(error: BaseException | None) -> bool:
    """Provider SDKs raise their own classes; all carry a 429 status or say so
    in the class name."""
    while error is not None:
        if getattr(error, "status_code", None) == TOO_MANY_REQUESTS:
            return True
        if "RateLimit" in type(error).__name__:
            return True
        error = error.__cause__
    return False
