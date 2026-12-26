import streamlit as st

from ui.design import page_title, plain, section
from ui.session import call, client, needed, people_by_label, succeeded
from ui.views.users.navigation import choices_from, forget_choices, open_group_list


def show_group(group: dict, users: list[dict]) -> None:
    sources = _shared_with(group)
    page_title(plain(group["name"]), _about(sources))
    _edit(group, users)
    section("Delete", "The people stay; only the group goes.")
    with st.popover("Delete group"):
        _delete(group, sources)


def _shared_with(group: dict) -> list[str]:
    """The names of the sources the group opens to its people."""
    return [
        source["name"]
        for source in needed(client().sources.all)
        if source["id"] in group["source_ids"] and not source["open_to_all"]
    ]


def _about(sources: list[str]) -> str:
    if not sources:
        return (
            "Not chosen for any data yet. You do that on a source's page, under Data."
        )
    return f"Can use {', '.join(plain(name) for name in sources)}"


def _edit(group: dict, users: list[dict]) -> None:
    group, users = choices_from(group, users)
    ids_by_label = people_by_label(users)
    members = [label for label, id in ids_by_label.items() if id in group["user_ids"]]
    with st.form(f"group-{group['id']}", border=False):
        name = st.text_input("Name", value=group["name"])
        people = st.multiselect(
            "People", list(ids_by_label), default=members, placeholder="Choose people"
        )
        if not st.form_submit_button("Save", type="primary"):
            return
        if not name.strip():
            st.error("Give the group a name.")
            return
        change = {
            "user_ids": [ids_by_label[label] for label in people],
            "known_user_ids": group["user_ids"],
        }
        if name != group["name"]:  # another admin's new name stays
            change["name"] = name
        if call(lambda: client().groups.update(group["id"], **change), "Saved"):
            forget_choices()
            st.rerun()


def _delete(group: dict, sources: list[str]) -> None:
    st.write("Delete this group? This cannot be undone.")
    if sources:
        names = ", ".join(plain(name) for name in sources)
        st.warning(
            f"Its people can no longer use **{names}**, unless they were chosen by name "
            "or through another group."
        )
    is_clicked = st.button("Delete", type="primary", key=f"delete-group-{group['id']}")
    if is_clicked and succeeded(lambda: client().groups.delete(group["id"]), "Deleted"):
        open_group_list()
        st.rerun()
