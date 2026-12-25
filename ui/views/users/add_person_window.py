import streamlit as st

from ui.session import call, clear_form, client, form_key
from ui.views.users.roles import ROLES

FORM = "add-user"


@st.dialog("Add person")
def add_person() -> None:
    with st.form(form_key(FORM), border=False):
        name = st.text_input("Name")
        email = st.text_input("Email")
        password = st.text_input(
            "Password (10+ characters)",
            type="password",
            help="Give it to them yourself. They can change it after signing in.",
        )
        role = st.radio("Role", list(ROLES), format_func=ROLES.get, horizontal=True)
        if not st.form_submit_button("Add person", type="primary"):
            return
        if not email.strip() or not password:
            st.error("Enter the person's email and a password.")
            return
        created = call(
            lambda: client().users.create(
                email=email, name=name, password=password, role=role
            ),
            "Added",
        )
        if created:
            clear_form(FORM)
            st.rerun()
