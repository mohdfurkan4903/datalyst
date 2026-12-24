"""Datalyst is not sure which source a question is about, and asks the person."""

import streamlit as st

from ui.design import plain
from ui.session import source_label
from ui.views.ask.current_chat import settle_on_source
from ui.views.ask.sending import send_question_next


def show_suggestion(chat: dict, suggestion: dict, *, can_choose: bool) -> None:
    best, others = suggestion["source"], suggestion["alternatives"]
    st.markdown(_which_source(best, others))
    if not can_choose:
        return
    with st.container(horizontal=True):
        for source in [best, *others] if best else others:
            st.button(
                f"Use {_name(source)}",
                key=f"use-{chat['number']}-{source['id']}",
                type="primary" if source is best else "secondary",
                on_click=use_source,
                args=(chat, source["id"]),
            )
    st.caption("Nothing was run yet. The list above has all your sources.")


def _which_source(best: dict | None, others: list[dict]) -> str:
    if not best:
        return "I can't tell which source this is about. Which one should I use?"
    guess = f"I think **{_name(best)}** is the right source for this"
    if not others:
        return f"{guess}. Shall I use it?"
    other = f"**{_name(others[0])}**" if len(others) == 1 else "another one"
    return f"{guess}, or did you mean {other}?"


def _name(source: dict) -> str:
    return plain(source_label(source))


def is_choosing_source(chat: dict) -> bool:
    """Whether the last message asks which source to use."""
    return bool(chat["messages"]) and "suggestion" in chat["messages"][-1]


def use_source(chat: dict, source_id: int) -> None:
    """The person chose the source: ask the same question again, now there."""
    if not is_choosing_source(chat):
        return  # a second click
    chat["messages"].pop()
    question = chat["messages"].pop()
    settle_on_source(chat, source_id)
    send_question_next(question["text"], spoken=question["spoken"])
