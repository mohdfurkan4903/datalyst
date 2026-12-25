import streamlit as st

from ui.design import section
from ui.session import call, client, needed


def show_access(source: dict) -> None:
    access = call(lambda: client().sources.access(source["id"]))
    everybody = needed(client().users.all)
    if access is None:
        return
    # Admins can use every source anyway.
    ids_by_label = {
        f"{user['name'] or user['email']} ({user['email']})": user["id"]
        for user in everybody
        if user["role"] != "admin"
    }
    section("Who can use it")
    # Not a form: the people are only asked for when access is limited.
    with st.container():
        _edit_access(source["id"], access, ids_by_label)


def _edit_access(source_id: int, access: dict, ids_by_label: dict[str, int]) -> None:
    was_open = access["open_to_all"]
    people_before = [
        label
        for label, user_id in ids_by_label.items()
        if user_id in access["user_ids"]
    ]
    is_open = st.radio(
        "Access",
        [True, False],
        index=0 if was_open else 1,
        format_func={True: "Everyone", False: "Only some people"}.get,
        horizontal=True,
        label_visibility="collapsed",
        key=f"access-{source_id}",
    )
    people = people_before
    if not is_open:
        people = st.multiselect(
            "People",
            list(ids_by_label),
            default=people_before,
            key=f"access-people-{source_id}",
            placeholder="Choose people",
            help="Admins can always use everything.",
        )
    is_changed = is_open != was_open or set(people) != set(people_before)
    if is_changed and st.button("Save access", type="primary"):
        # Admins on the list aren't shown, but may stop being admins one day.
        not_shown = set(access["user_ids"]) - set(ids_by_label.values())
        user_ids = [ids_by_label[label] for label in people] + sorted(not_shown)
        if call(
            lambda: client().sources.set_access(source_id, is_open, user_ids),
            "Access saved",
        ):
            st.rerun()
