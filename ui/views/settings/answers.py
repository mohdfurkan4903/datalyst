import streamlit as st

from ui.design import written
from ui.session import attempt, client
from ui.views.answers_in_words import (
    ABOUT,
    IF_OFF,
    IF_ON,
    NAME,
    NOT_SENT_ANY_MORE,
    SENT_FROM_NOW_ON,
)
from ui.views.settings.fields import draw_field

SAVED = "answers-saved"


def show_answers(options: list[dict]) -> None:
    """Not in a form: what the switch means is shown before it is saved."""
    st.write(ABOUT)
    [option] = [option for option in options if option["name"] == NAME]
    version = st.session_state.setdefault("answers-rev", 0)
    entry = draw_field(option, version)
    if entry.value and entry.is_changed:
        st.warning(IF_ON, icon=":material/upload:")
    elif entry.value:
        st.info(IF_ON, icon=":material/upload:")
    else:
        st.info(IF_OFF, icon=":material/lock:")
    if option["source"] == "env":
        st.caption(
            ":material/lock: This is set by the server's environment, and can't be "
            "changed here."
        )
        return
    if st.button("Save", type="primary", disabled=not entry.is_changed):
        _, error = attempt(lambda: client().settings.update({NAME: entry.value}, []))
        if error is not None:
            st.error(written(error))
            return
        st.session_state["answers-rev"] += 1
        st.session_state[SAVED] = SENT_FROM_NOW_ON if entry.value else NOT_SENT_ANY_MORE
        st.rerun()
    if message := st.session_state.pop(SAVED, None):
        st.success(message)
