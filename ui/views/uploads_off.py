import streamlit as st


def say_uploads_are_off() -> None:
    """Admins never see this: they can always add files and sheets."""
    st.info("Adding files and Google Sheets is turned off. Ask an admin to turn it on.")
