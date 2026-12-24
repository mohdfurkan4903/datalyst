import streamlit as st

from ui.session import call, clear_form, client, form_key
from ui.views.connection_form import connection_form
from ui.views.sources.added_source import show_as_added
from ui.views.sources.connection_test import show_connection_test
from ui.views.sources.privacy import policy_choice

FORM = "add"


def add_database_form() -> None:
    st.caption(
        "Use a database login that can only read. Datalyst blocks writes too, "
        "but a read-only login is the strongest guarantee."
    )
    form = form_key(FORM)
    name = st.text_input("Name", placeholder="Sales", key=f"{form}-name").strip()
    connection, problems = connection_form(form)
    policy = policy_choice(key=f"{form}-policy")
    test_column, add_column, _ = st.columns([1, 1, 2])
    if test_column.button("Test connection", key="add-test", width="stretch"):
        show_connection_test(connection, problems)
    if add_column.button("Test and add", type="primary", key="add-go", width="stretch"):
        if not name:
            problems = ["Give the source a name.", *problems]
        if problems:
            st.error(" ".join(problems))
        else:
            _create(name, connection, policy)


def _create(name: str, connection: dict, policy: str) -> None:
    source = call(
        lambda: client().sources.create(
            name=name, connection=connection, llm_data_policy=policy
        )
    )
    if source:
        show_as_added(source)
        clear_form(FORM)  # the password too
        st.rerun()
