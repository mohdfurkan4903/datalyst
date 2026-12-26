import streamlit as st

from ui.design import ago, plain, section, written
from ui.session import call, client, needed, source_label, succeeded
from ui.views import sheets
from ui.views.privacy import policy_choice
from ui.views.sources.access import show_access
from ui.views.sources.describe_offer import describe_button
from ui.views.sources.edit_connection import edit_connection
from ui.views.sources.navigation import open_list
from ui.views.sources.uploads import is_upload, upload_panel

CHECKING = "Checking for changes. Reload the page in a minute to see what was found."
WHAT_ELSE_GOES = "Everyone's chats, questions and memories about it are deleted too."


def manage_as_owner(source: dict) -> None:
    _show_problem(source)
    if source["status"] == "new":
        st.info("Datalyst is reading your data. It is ready to ask about in a minute.")
    upload_panel(source)
    _delete_button(
        source,
        f"Delete **{plain(source_label(source))}** from Datalyst? {_what_else_goes(source)}",
        key=f"delete-mine-{source['id']}",
    )


def _what_else_goes(source: dict) -> str:
    if source_label(source) == source["name"]:
        return WHAT_ELSE_GOES
    return "Your chats, questions and memories about it are deleted too."


def manage_as_admin(source: dict) -> None:
    status = needed(lambda: client().sources.status(source["id"]))
    latest = status.get("source", source)
    _show_problem(latest)
    if status and not status.get("workers"):
        st.warning(
            "The background worker is not running, so new tables and schema "
            "changes are not picked up."
        )
    _check_for_changes(source, latest.get("last_checked_at"))

    _show_description(source)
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


def _show_description(source: dict) -> None:
    section("Description", "What the data means. It makes answers better.")
    if source.get("description"):
        st.text(source["description"])
    describe_button(source, key=f"describe-{source['id']}")


def _show_problem(source: dict) -> None:
    """Most of a bucket can be of use while one of its files can't be read."""
    if not source.get("status_detail"):
        return
    show = st.error if source["status"] == "error" else st.warning
    show(written(source["status_detail"]))


def _check_for_changes(source: dict, last_checked_at: str | None) -> None:
    with st.container(horizontal=True, vertical_alignment="center"):
        # Google Sheets have a button of their own, which waits for the result.
        if source["kind"] != sheets.KIND and st.button(
            "Check for changes", icon=":material/sync:"
        ):
            call(lambda: client().sources.sync(source["id"]), CHECKING)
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
