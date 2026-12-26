"""An answer of one row is a sentence: a table would hide it among lines."""

import re
from typing import Any

import streamlit as st

from ui.charts.columns import is_identifier
from ui.charts.labels import as_words
from ui.design import plain, written
from ui.speech.words import say_value

MOST_IN_A_SENTENCE = 4


def show_only_row(columns: list[str], row: list[Any]) -> None:
    facts = [
        f"{plain(as_words(name))}: **{_shown(name, value)}**"
        for name, value in zip(columns, row, strict=True)
    ]
    is_short = len(facts) <= MOST_IN_A_SENTENCE
    st.markdown(", ".join(facts) if is_short else "  \n".join(facts))


def number_as_text(name: str, value: Any) -> str:
    """Order 10432 is a name, not an amount of 10,432."""
    return str(value) if is_identifier(name) else say_value(value)


def all_said(text: str, columns: list[str], row: list[Any]) -> bool:
    """Whether a text gives every value of the row exactly. A rounded one doesn't."""
    return bool(text) and all(
        _is_said(text, name, value) for name, value in zip(columns, row, strict=True)
    )


def _is_said(text: str, name: str, value: Any) -> bool:
    if value is None or isinstance(value, bool | list | dict):
        return False
    ways = {number_as_text(name, value).strip()}
    if isinstance(value, int):
        ways |= {str(value), f"{value:,}"}
    # Not 2,000 in 12,000, nor 12 in 12.5.
    return any(
        re.search(rf"(?<![\w.,]){re.escape(way)}(?![\w]|[.,]\d)", text) for way in ways
    )


def _shown(name: str, value: Any) -> str:
    return written(number_as_text(name, value).strip())
