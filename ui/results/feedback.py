import streamlit as st

from ui.results.promote import promote_button
from ui.session import call, client, is_admin


def feedback_bar(
    entry_id: int, key: str, can_promote: bool, given: int | None = None
) -> None:
    with st.container(key=f"icons-{key}", horizontal=True, vertical_alignment="center"):
        feedback_buttons(entry_id, key, given)
    if is_admin() and can_promote:
        promote_button(entry_id, key)


def feedback_buttons(entry_id: int, key: str, given: int | None) -> None:
    saved = st.session_state.setdefault("feedback", {})
    current = saved.get(entry_id, given)
    for value, name, icon, hint in (
        (1, "Correct", "thumb_up", "This answer is right"),
        (-1, "Wrong", "thumb_down", "This answer is wrong"),
    ):
        chosen = current == value
        clicked = st.button(
            name,
            icon=f":material/{icon}:",
            key=f"feedback-{value}-{key}",
            help=f"{hint} (your feedback)" if chosen else hint,
            type="secondary" if chosen else "tertiary",
        )
        if clicked and call(
            lambda v=value: client().questions.feedback(entry_id, v) or True,
            "Thanks, feedback saved",
        ):
            saved[entry_id] = value
            st.rerun()
