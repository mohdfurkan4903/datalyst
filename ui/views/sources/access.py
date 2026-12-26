import streamlit as st

from ui.design import plain, section
from ui.session import (
    as_first_shown,
    call,
    clear_form,
    client,
    form_key,
    needed,
    people_by_label,
)
from ui.views.who_can_use import WHO


def show_access(source: dict) -> None:
    access = call(lambda: client().sources.access(source["id"]))
    everybody = needed(client().users.all)
    groups = needed(client().groups.all)
    if access is None:
        return
    access = as_first_shown(form_key(_form(source["id"])), access)
    # Admins can use every source anyway, and the owner always this one.
    others = [user for user in everybody if user["role"] != "admin"]
    owner = next((u for u in others if u["id"] == source.get("owner_id")), None)
    people = people_by_label([user for user in others if user != owner])
    section("Who can use it")
    # Not a form: the people are only asked for when access is limited.
    with st.container():
        _edit_access(source["id"], access, people, groups, owner)


def _edit_access(
    source_id: int,
    access: dict,
    people: dict[str, int],
    groups: list[dict],
    owner: dict | None,
) -> None:
    is_open = st.radio(
        "Access",
        list(WHO),
        index=0 if access["open_to_all"] else 1,
        format_func=WHO.get,
        horizontal=True,
        label_visibility="collapsed",
        key=form_key(_form(source_id)),
    )
    user_ids, group_ids = access["user_ids"], access["group_ids"]
    if not is_open:
        if groups:
            ids_by_name = {group["name"]: group["id"] for group in groups}
            group_ids = _pick("groups", ids_by_name, group_ids, source_id)
        user_ids = _pick("people", people, user_ids, source_id)
        is_anyone_chosen = group_ids or set(user_ids) & set(people.values())
        _give_hints(groups, owner, is_nobody_chosen=not is_anyone_chosen)
    is_changed = (
        is_open != access["open_to_all"]
        or set(user_ids) != set(access["user_ids"])
        or set(group_ids) != set(access["group_ids"])
    )
    if is_changed and st.button("Save access", type="primary"):
        _save(source_id, access, is_open, user_ids, group_ids)


def _give_hints(groups: list[dict], owner: dict | None, is_nobody_chosen: bool) -> None:
    if not groups:
        st.caption("For a whole team at once, make a group under People.")
    if owner:
        name = plain(owner["name"] or owner["email"])
        st.caption(f"{name} added this and can always use it.")
    elif is_nobody_chosen:
        st.caption("With nobody chosen, only admins can use it.")


def _save(
    source_id: int, seen: dict, is_open: bool, user_ids: list[int], group_ids: list[int]
) -> None:
    saved = call(
        lambda: client().sources.set_access(
            source_id, is_open, user_ids, group_ids, seen
        ),
        "Access saved",
    )
    if saved:
        clear_form(_form(source_id))
        st.rerun()


def _form(source_id: int) -> str:
    return f"access-{source_id}"


def _pick(
    what: str, ids_by_label: dict[str, int], chosen: list[int], source_id: int
) -> list[int]:
    labels = st.multiselect(
        what.capitalize(),
        list(ids_by_label),
        default=[label for label, id in ids_by_label.items() if id in chosen],
        key=f"{what}-{form_key(_form(source_id))}",
        placeholder=f"Choose {what}",
        help="Admins can always use everything." if what == "people" else None,
    )
    # The owner and admins on the list aren't shown. Admins may stop being admins.
    not_shown = set(chosen) - set(ids_by_label.values())
    return [ids_by_label[label] for label in labels] + sorted(not_shown)
