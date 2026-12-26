"""A span for every call to the AI model, following the OpenTelemetry GenAI
conventions: model, token usage, timing, and (if allowed) the messages."""

from typing import Any
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import BaseMessage
from langchain_core.outputs import LLMResult
from opentelemetry import trace
from opentelemetry.trace import Span

from datalyst.llm.usage import first_generation
from datalyst.telemetry.attributes import fail, json_text, set_attributes, text
from datalyst.telemetry.tracing import record_prompts, tracer

# LangChain's provider names, mapped to the GenAI convention's where they differ.
PROVIDERS = {"google_genai": "gcp.gen_ai", "azure": "azure.ai.openai"}
ROLES = {"human": "user", "ai": "assistant", "system": "system"}


class LLMTracer(BaseCallbackHandler):
    """Attach to a chat model with ``callbacks=[LLMTracer()]``."""

    raise_error = False
    run_inline = True

    def __init__(self, provider: str | None = None, model: str | None = None) -> None:
        self._provider = provider
        self._model = model
        self._spans: dict[UUID, Span] = {}

    def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[BaseMessage]],
        *,
        run_id: UUID,
        metadata: dict[str, Any] | None = None,
        invocation_params: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        if not trace.get_current_span().is_recording():
            return
        metadata = metadata or {}
        parameters = invocation_params or kwargs.get("invocation_params") or {}
        model = _requested_model(metadata, parameters) or self._model
        provider = self._provider or metadata.get("ls_provider")
        span = tracer().start_span(f"chat {model}" if model else "chat")
        set_attributes(
            span,
            **{
                "gen_ai.operation.name": "chat",
                "gen_ai.provider.name": PROVIDERS.get(provider, provider),
                "gen_ai.request.model": model,
                "gen_ai.request.temperature": metadata.get("ls_temperature"),
                "datalyst.purpose": getattr(trace.get_current_span(), "name", None),
            },
        )
        if record_prompts() and messages:
            span.set_attribute(
                "gen_ai.input.messages",
                json_text([_as_dict(message) for message in messages[0]]),
            )
        self._spans[run_id] = span

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: Any) -> None:
        span = self._spans.pop(run_id, None)
        if span is None:
            return
        generation = first_generation(response)
        message = getattr(generation, "message", None)
        set_attributes(
            span,
            **_token_counts(message, response.llm_output),
            **_about_response(message),
        )
        if record_prompts() and generation is not None:
            span.set_attribute(
                "gen_ai.output.messages",
                json_text([{"role": "assistant", "content": generation.text}]),
            )
        span.end()

    def on_llm_error(
        self, error: BaseException, *, run_id: UUID, **kwargs: Any
    ) -> None:
        span = self._spans.pop(run_id, None)
        if span is None:
            return
        span.record_exception(error)
        span.set_attribute("error.type", type(error).__name__)
        fail(span, f"{type(error).__name__}: {text(str(error))}")
        span.end()


def _requested_model(
    metadata: dict[str, Any], parameters: dict[str, Any]
) -> str | None:
    return (
        metadata.get("ls_model_name")
        or parameters.get("model")
        or parameters.get("model_name")
    )


def _token_counts(
    message: BaseMessage | None, llm_output: dict[str, Any] | None
) -> dict[str, int | None]:
    """From the message, or for providers that don't say it there, from the call."""
    of_message = getattr(message, "usage_metadata", None) or {}
    of_call = (llm_output or {}).get("token_usage") or {}
    return {
        "gen_ai.usage.input_tokens": (
            of_message.get("input_tokens") or of_call.get("prompt_tokens")
        ),
        "gen_ai.usage.output_tokens": (
            of_message.get("output_tokens") or of_call.get("completion_tokens")
        ),
    }


def _about_response(message: BaseMessage | None) -> dict[str, Any]:
    metadata = getattr(message, "response_metadata", None) or {}
    finish_reason = metadata.get("finish_reason")
    return {
        "gen_ai.response.model": metadata.get("model_name") or metadata.get("model"),
        "gen_ai.response.finish_reasons": [finish_reason] if finish_reason else None,
    }


def _as_dict(message: BaseMessage) -> dict[str, Any]:
    content = message.content
    if not isinstance(content, str):
        content = json_text(content)
    return {"role": ROLES.get(message.type, message.type), "content": content}
