from collections.abc import Callable

import streamlit as st

from ui.session import call, clear_form, client, form_key, is_admin
from ui.views.privacy import policy_choice
from ui.views.sheets.sheet_fields import (
    is_private_choice,
    key_file_field,
    links_field,
)
from ui.views.who_can_use import who_can_use

FORM = "sheets"


def add_form(added: Callable[[dict], None]) -> None:
    """``added`` gets the new source."""
    st.caption(
        "Ask questions about a Google Sheet. Datalyst keeps a copy and fetches the "
        "sheet again every 15 minutes. It never changes the sheet."
    )
    form = form_key(FORM)
    name = st.text_input("Name", placeholder="Budget", key=f"{form}-name").strip()
    links = links_field(form, saved_links=[])
    is_private = is_private_choice(form, "Who can open the sheet")
    key = None
    if is_private:
        key = key_file_field(form, "Key of the service account (JSON)")
    policy = policy_choice(key=f"{form}-policy")
    open_to_all = is_admin() and who_can_use(f"{form}-who")
    if not st.button("Connect", type="primary", key=f"{form}-connect"):
        return
    if not name or not links:
        st.error("Give the source a name and paste the link to a sheet.")
    elif is_private and not key:
        st.error("Choose the key file of the service account.")
    else:
        _create(name, links, key, policy, open_to_all, added)


def _create(
    name: str,
    links: list[str],
    key: str | None,
    policy: str,
    open_to_all: bool,
    added: Callable[[dict], None],
) -> None:
    with st.spinner("Fetching the sheet…"):
        source = call(
            lambda: client().sheets.create(name, links, key, policy, open_to_all)
        )
    if source:
        added(source)
        clear_form(FORM)
        st.rerun()
