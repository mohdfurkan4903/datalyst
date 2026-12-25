import streamlit as st

from ui.design import count, nothing_yet, row, rows
from ui.views.users.add_group_window import add_group
from ui.views.users.navigation import open_group


def show_group_list(groups: list[dict], users: list[dict]) -> None:
    st.caption(
        "Give a whole team access to data at once: make a group here, then choose it "
        "under Data."
    )
    if st.button("Add group", icon=":material/add:"):
        add_group(users)
    if not groups:
        nothing_yet("No groups yet.")
        return
    with rows("groups"):
        for group in groups:
            _show_row(group)


def _show_row(group: dict) -> None:
    people = count(len(group["user_ids"]), "person", "people")
    with row(f"group-{group['id']}", group["name"], people):
        st.button(
            "Manage",
            key=f"manage-group-{group['id']}",
            on_click=open_group,
            args=(group["id"],),
        )
