import streamlit as st

from ui.design import ago, section, written
from ui.session import call, client, needed, succeeded
from ui.views import sheets
from ui.views.privacy import policy_choice
from ui.views.sources.access import show_access
from ui.views.sources.edit_connection import edit_connection
from ui.views.sources.navigation import open_list
from ui.views.sources.uploads import is_upload, upload_panel

WHAT_ELSE_GOES = "Everyone's chats, questions and memories about it are deleted too."


def manage_as_owner(source: dict) -> None:
    if source.get("status_detail"):
        st.error(written(source["status_detail"]))
    elif source["status"] == "new":
        st.info("Datalyst is reading your data. It is ready to ask about in a minute.")
    upload_panel(source)
    _delete_button(
        source,
        f"Delete **{source['name']}** from Datalyst? {WHAT_ELSE_GOES}",
        key=f"delete-mine-{source['id']}",
    )


def manage_as_admin(source: dict) -> None:
    status = needed(lambda: client().sources.status(source["id"]))
    latest = status.get("source", source)
    if latest.get("status_detail"):
        st.error(written(latest["status_detail"]))
    if status and not status.get("workers"):
        st.warning(
            "The background worker is not running, so new tables and schema "
            "changes are not picked up."
        )
    _check_for_changes(source, latest.get("last_checked_at"))

    if is_upload(source):
        upload_panel(source)
    show_access(source)
    if not is_upload(source):
        edit_connection(source)
    _edit_privacy(source)

    section("Delete", "The original data is never touched.")
    _delete_button(
        source,
        f"Delete this and everything Datalyst learned about it? {WHAT_ELSE_GOES}",
        key=f"delete-{source['id']}",
    )


def _check_for_changes(source: dict, last_checked_at: str | None) -> None:
    with st.container(horizontal=True, vertical_alignment="center"):
        # Google Sheets have a button of their own, which waits for the result.
        if source["kind"] != sheets.KIND and st.button(
            "Check for changes", icon=":material/sync:"
        ):
            call(lambda: client().sources.sync(source["id"]), "Checking for changes")
        st.caption(f"Last checked {ago(last_checked_at)}")


def _edit_privacy(source: dict) -> None:
    with st.expander("Privacy"), st.form(f"edit-{source['id']}", border=False):
        policy = policy_choice(source["llm_data_policy"])
        if st.form_submit_button("Save") and call(
            lambda: client().sources.update(source["id"], llm_data_policy=policy),
            "Saved",
        ):
            st.rerun()


def _delete_button(source: dict, question: str, key: str) -> None:
    with st.popover("Delete from Datalyst"):
        st.write(question)
        is_clicked = st.button("Delete", type="primary", key=key)
        if is_clicked and succeeded(
            lambda: client().sources.delete(source["id"]), "Deleted"
        ):
            open_list()
            st.rerun()
