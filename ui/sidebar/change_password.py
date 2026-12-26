import streamlit as st

from ui.client import ApiError
from ui.design import written
from ui.session import client, sign_out


def change_password_form() -> None:
    with st.form("password", clear_on_submit=True, border=False):
        current = st.text_input("Current password", type="password")
        new = st.text_input("New password (10+ characters)", type="password")
        again = st.text_input("New password again", type="password")
        if not st.form_submit_button("Change password"):
            return
        if new != again:
            st.error("The new passwords do not match.")
            return
        if new == current:
            st.error("That is your current password. Choose another one.")
            return
        try:
            client().account.change_password(current, new)
        except ApiError as error:
            # Not ``call``: a wrong password is no session that ended.
            st.error(written(error.message))
        else:
            sign_out("Password changed. Sign in with the new password.")
            st.rerun()
