from collections.abc import Callable

import streamlit as st

from ui.session import call, clear_form, client, form_key
from ui.views.privacy import policy_choice
from ui.views.s3.bucket_fields import bucket_fields, choose_access, missing
from ui.views.who_can_use import who_can_use

FORM = "s3"


def add_form(added: Callable[[dict], None]) -> None:
    """``added`` gets the new source."""
    st.caption(
        "Ask questions about the CSV, Excel, Parquet and PDF files in a bucket. "
        "Datalyst keeps a copy and looks for new and changed files every 15 minutes. "
        "It never changes the bucket."
    )
    form = form_key(FORM)
    access = choose_access({}, form)
    # One form: all fields are sent together, so none is lost to a redrawn page.
    with st.form(form, border=False):
        name = st.text_input("Name", placeholder="Data lake", key=f"{form}-name")
        settings = bucket_fields({}, form, access)
        policy = policy_choice(key=f"{form}-policy")
        open_to_all = who_can_use(f"{form}-who")
        if not st.form_submit_button("Connect", type="primary"):
            return
    name = name.strip()
    if not name or not settings["bucket"]:
        st.error("Give the source a name and enter the bucket.")
        return
    if problem := missing(settings, access):
        st.error(problem)
        return
    with st.spinner("Looking into the bucket…"):
        source = call(
            lambda: client().s3.create(
                name=name, llm_data_policy=policy, open_to_all=open_to_all, **settings
            )
        )
    if source:
        added(source)
        clear_form(FORM)
        st.rerun()
