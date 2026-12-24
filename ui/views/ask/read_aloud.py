import streamlit as st

from ui.speech import speak

READ_ALOUD = "read-aloud"


def reads_aloud() -> bool:
    """This session's choice. Off in every new session until turned on."""
    return bool(st.session_state.get(READ_ALOUD, False))


def read_aloud_switch() -> None:
    # Kept apart from the widget: Streamlit forgets a widget's value when the user
    # looks at another page, but this session's choice should stay.
    was_on = reads_aloud()
    is_on = st.toggle(
        "Read answers aloud",
        value=was_on,
        key=f"{READ_ALOUD}-switch",
        help="Read a short summary when you ask by voice. Listen always works.",
    )
    if was_on and not is_on:
        speak("")  # turned off while talking
    st.session_state[READ_ALOUD] = is_on
