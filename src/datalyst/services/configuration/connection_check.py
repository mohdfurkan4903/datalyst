import logging
import time
from typing import Any

from datalyst.config import Settings
from datalyst.core.exceptions import ConfigurationError, DatalystError, brief

logger = logging.getLogger(__name__)


def check_connection(settings: Settings, target: str) -> dict[str, Any]:
    """Make one small call to the configured model."""
    started = time.perf_counter()
    try:
        detail = _call_model(settings, target)
    except DatalystError as e:
        return {"ok": False, "detail": brief(e)}
    except Exception as e:
        logger.warning("Connection test for %s failed", target, exc_info=True)
        return {"ok": False, "detail": explain_provider_error(e)}
    return {
        "ok": True,
        "detail": detail,
        "duration_ms": round((time.perf_counter() - started) * 1000),
    }


def _call_model(settings: Settings, target: str) -> str:
    """Says something about the answer, for the admin to see."""
    from datalyst.llm.reading_aloud import check_voice
    from datalyst.llm.speech import check_speech

    if target == "llm":
        return _ask_model(settings)
    if target == "describe":
        return _ask_model(settings.describe_settings())
    if target == "embeddings":
        return _embed_text(settings)
    if target == "voice":
        return check_speech(settings)
    if target == "reading":
        return check_voice(settings)
    raise ConfigurationError(
        "Test 'llm', 'describe', 'embeddings', 'voice' or 'reading'."
    )


def _ask_model(settings: Settings) -> str:
    from datalyst.llm import create_chat_model
    from datalyst.llm.messages import message_text

    reply = create_chat_model(settings).invoke("Reply with the single word OK.")
    return message_text(reply).strip()[:80] or "empty reply"


def _embed_text(settings: Settings) -> str:
    from datalyst.llm import create_embeddings

    embeddings = create_embeddings(settings)
    if embeddings is None:
        raise ConfigurationError("Embeddings are off: choose a provider first.")
    vector = embeddings.embed_query("orders per customer")
    return f"{len(vector)}-dimension vectors"


def explain_provider_error(error: Exception) -> str:
    """What to check. The providers' libraries each have their own errors, but all
    carry the HTTP status or say in their name what happened."""
    status = getattr(error, "status_code", None) or getattr(error, "code", None)
    name = type(error).__name__
    if status in (401, 403):
        return "The provider did not accept the API key. Check that it is complete."
    if status == 404:
        return (
            "The server has no such model, or this is not its address. Check the "
            "model's name; the address of your own server usually ends in /v1."
        )
    if status == 429:
        return "It is set up, but the provider's usage limit is reached for now."
    if "Timeout" in name:
        return "The server did not answer in time. Try again, or check its address."
    if "Connect" in name:
        return (
            "Could not reach the server. Check the server address, and that the "
            "server is running."
        )
    return f"The provider refused the call: {brief(error)}"
