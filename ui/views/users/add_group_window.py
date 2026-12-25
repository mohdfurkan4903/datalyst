import streamlit as st

from ui.session import call, clear_form, client, form_key, people_by_label

FORM = "add-group"


@st.dialog("Add group")
def add_group(users: list[dict]) -> None:
    ids_by_label = people_by_label(users)
    with st.form(form_key(FORM), border=False):
        name = st.text_input("Name", placeholder="Sales")
        people = st.multiselect(
            "People", list(ids_by_label), placeholder="Choose people"
        )
        if not st.form_submit_button("Add group", type="primary"):
            return
        if not name.strip():
            st.error("Give the group a name.")
            return
        user_ids = [ids_by_label[label] for label in people]
        if call(lambda: client().groups.create(name, user_ids), "Added"):
            clear_form(FORM)
            st.rerun()
