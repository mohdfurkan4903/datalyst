import json

import streamlit as st


def show_ai_call(attributes: dict) -> None:
    st.caption(" · ".join(_facts(attributes)))
    sent = _parse_messages(attributes.get("gen_ai.input.messages"))
    replies = _parse_messages(attributes.get("gen_ai.output.messages"))
    if not sent and not replies:
        st.caption(
            "The messages are not kept. An admin can turn on "
            "“Keep the messages sent to the AI” under Settings → Advanced."
        )
        return
    for message in sent:
        _show_message(message.get("role", "message").title(), message)
    for message in replies:
        _show_message("Reply", message)


def _facts(attributes: dict) -> list[str]:
    """The provider, the model, the tokens and why it ended, as far as known."""
    facts = [
        attributes.get("gen_ai.provider.name"),
        attributes.get("gen_ai.response.model")
        or attributes.get("gen_ai.request.model"),
    ]
    tokens_in = attributes.get("gen_ai.usage.input_tokens")
    tokens_out = attributes.get("gen_ai.usage.output_tokens")
    if tokens_in is not None or tokens_out is not None:
        facts.append(f"{tokens_in or 0:,} tokens in, {tokens_out or 0:,} out")
    if reasons := attributes.get("gen_ai.response.finish_reasons"):
        facts.append("finished: " + ", ".join(reasons))
    return [str(fact) for fact in facts if fact]


def _parse_messages(text: str | None) -> list[dict]:
    """Text that is not JSON, such as one that was cut off, is one message."""
    if not text:
        return []
    try:
        messages = json.loads(text)
    except ValueError:
        return [{"role": "message", "content": text}]
    return messages if isinstance(messages, list) else [{"content": messages}]


def _show_message(title: str, message: dict) -> None:
    st.markdown(f"**{title}**")
    st.code(str(message.get("content", "")), language="markdown", wrap_lines=True)
