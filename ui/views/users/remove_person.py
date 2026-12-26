import streamlit as st

from ui.design import plain
from ui.session import client, needed, succeeded
from ui.views.users.navigation import open_list

# The server deletes these with their owner, unless everyone may use them.
KINDS_DELETED_WITH_OWNER = ("files", "sqlite-upload", "google-sheets", "s3")


def remove_person(user_id: int) -> None:
    st.write(
        "Remove this person, with their chats and memories? This cannot be undone."
    )
    sources = _sources_deleted_with(user_id)
    if sources:
        names = ", ".join(plain(source["name"]) for source in sources)
        st.warning(
            f"The data they added is deleted too, for everyone who uses "
            f"it: **{names}**. To keep a source, first open it to everyone "
            "on the Data page."
        )
    is_clicked = st.button("Remove person", type="primary", key=f"remove-{user_id}")
    if is_clicked and succeeded(lambda: client().users.delete(user_id), "Removed"):
        open_list()
        st.rerun()


def _sources_deleted_with(user_id: int) -> list[dict]:
    return [
        source
        for source in needed(client().sources.all)
        if source["owner_id"] == user_id
        and source["kind"] in KINDS_DELETED_WITH_OWNER
        and not source["open_to_all"]
    ]
