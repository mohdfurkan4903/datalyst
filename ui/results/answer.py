import re

import streamlit as st

from ui.design import written
from ui.results.actions import answer_actions
from ui.results.result import show_result
from ui.speech import NOTED

TOO_SLOW = ("maximum execution time", "and was stopped")


def show_answer(answer: dict, key: str) -> None:
    for note in answer.get("memory_notes", []):
        st.caption(f":material/bookmark: {written(note)}")
    if answer.get("noted"):
        st.write(NOTED)
    elif reworded(answer.get("question"), answer.get("rewritten_question")):
        st.caption(f"Interpreted as: {written(answer['rewritten_question'])}")
    if answer.get("error"):
        show_failure(answer["error"])
    if text := answer.get("text"):
        show_text(text)
    show_result(
        answer.get("result"),
        key,
        answer.get("question"),
        answer.get("query"),
        text,
    )
    answer_actions(answer, key, can_promote=bool(answer.get("result")))


def show_text(text: str) -> None:
    st.markdown(written(text))  # it holds values from the database


def show_failure(error: str) -> None:
    """Why there is no answer: what to do about it first, then the reason."""
    if error.startswith("Declined"):
        reason = error.removeprefix("Declined").lstrip(": ")
        st.info(written(reason[:1].upper() + reason[1:]))
    elif any(words in error for words in TOO_SLOW):
        st.error(
            "This took too long and was stopped. Try a narrower question, such as a "
            "shorter period."
        )
    elif error.startswith(("The AI model", "The database can't be reached")):
        st.error(written(error))
    else:
        st.error(
            "I couldn't answer this. Try asking it another way.\n\n"
            f":small[{written(error)}]"
        )


def reworded(asked: str | None, rewritten: str | None) -> bool:
    """Whether the question was understood in other words than it was asked."""

    def words(text: str | None) -> list[str]:
        return re.findall(r"\w+", (text or "").casefold())

    return bool(rewritten) and words(asked) != words(rewritten)
