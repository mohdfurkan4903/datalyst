"""A span for every call to the AI model, following the OpenTelemetry GenAI
conventions: model, token usage, timing, and (if allowed) the messages."""

from typing import Any
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import BaseMessage
from langchain_core.outputs import LLMResult
from opentelemetry import trace
from opentelemetry.trace import Span

from datalyst.telemetry.tracing import (
    MAX_PROMPT,
    fail,
    json_text,
    record_prompts,
    set_attributes,
    text,
    tracer,
)

# LangChain's provider names, mapped to the GenAI convention's where they differ.
PROVIDERS = {"google_genai": "gcp.gen_ai", "azure": "azure.ai.openai"}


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
        params = invocation_params or kwargs.get("invocation_params") or {}
        model = (
            metadata.get("ls_model_name")
            or params.get("model")
            or params.get("model_name")
            or self._model
        )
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
                json_text([_message(m) for m in messages[0]], MAX_PROMPT),
            )
        self._spans[run_id] = span

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: Any) -> None:
        span = self._spans.pop(run_id, None)
        if span is None:
            return
        generation = response.generations[0][0] if response.generations else None
        message = getattr(generation, "message", None)
        usage = getattr(message, "usage_metadata", None) or {}
        meta = getattr(message, "response_metadata", None) or {}
        token_usage = (response.llm_output or {}).get("token_usage") or {}
        set_attributes(
            span,
            **{
                "gen_ai.usage.input_tokens": usage.get("input_tokens")
                or token_usage.get("prompt_tokens"),
                "gen_ai.usage.output_tokens": usage.get("output_tokens")
                or token_usage.get("completion_tokens"),
                "gen_ai.response.model": meta.get("model_name") or meta.get("model"),
                "gen_ai.response.finish_reasons": [meta["finish_reason"]]
                if meta.get("finish_reason")
                else None,
            },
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


def _message(message: BaseMessage) -> dict[str, Any]:
    roles = {"human": "user", "ai": "assistant", "system": "system"}
    content = message.content
    if not isinstance(content, str):
        content = json_text(content)
    return {"role": roles.get(message.type, message.type), "content": content}
