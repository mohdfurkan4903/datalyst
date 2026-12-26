import streamlit as st

from ui.design import plain
from ui.session import call, clear_form, client, form_key
from ui.views.connect.setup_help import show_token_setups

FORM = "new-token"
USUAL_DAYS = 90


def show_new_token(most_days: int, url: str) -> None:
    """The token that was just made, until it is copied, or else the form for one."""
    created = st.session_state.get("new_token")
    if created:
        _show_once(created, url)
    else:
        _create_form(most_days)


def _show_once(created: dict, url: str) -> None:
    st.success(
        f"Token **{plain(created['token']['name'])}** created. Copy it now: Datalyst "
        "keeps only a fingerprint and cannot show it again."
    )
    st.code(created["secret"], language="text")
    show_token_setups(url, created["secret"], is_open=True)
    if st.button("I have copied it", type="primary"):
        del st.session_state["new_token"]
        st.rerun()


def _create_form(most_days: int) -> None:
    with st.form(form_key(FORM), border=False):
        name = st.text_input("Name", placeholder="Claude Code on my laptop").strip()
        days = st.number_input(
            "Expires after (days)",
            value=min(USUAL_DAYS, most_days),
            step=1,
        )
        if not st.form_submit_button("Create token"):
            return
        if not name:
            st.error("Give the token a name, such as the tool it is for.")
            return
        if not 1 <= days <= most_days:
            st.error(f"A token can last 1 to {most_days} days.")
            return
        created = call(lambda: client().ai_tools.create_token(name, int(days)))
        if created:
            clear_form(FORM)
            st.session_state.new_token = created
            st.rerun()
