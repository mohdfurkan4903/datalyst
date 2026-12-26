import streamlit as st

from ui.design import page_title, plain, section
from ui.session import call, client, current_user
from ui.views.users.person import is_me, name_of
from ui.views.users.remove_person import remove_person
from ui.views.users.roles import ROLES


def show_person(user: dict, groups: list[dict]) -> None:
    their_groups = [g["name"] for g in groups if user["id"] in g["user_ids"]]
    page_title(plain(name_of(user)), plain(" · ".join([user["email"], *their_groups])))
    section("Name and email", "The email is what they sign in with.")
    _edit_name(user)
    if is_me(user):
        st.info(
            "This is you. Change your own password from the menu with your name; "
            "another admin can change your role or remove you."
        )
        return
    if not user["active"]:
        st.warning("This person is blocked: they can't sign in.")
    section("Role", "A new role signs them out, so that it counts at once.")
    _edit_role(user)
    section("New password", "Give it to them yourself: Datalyst sends no email.")
    _set_password(user)
    section("Access", "Someone who is blocked is signed out at once.")
    with st.container(horizontal=True):
        _block_or_unblock(user)
        with st.popover("Remove"):
            remove_person(user["id"])


def _edit_name(user: dict) -> None:
    with st.form(f"name-{user['id']}", border=False):
        name = st.text_input("Name", user["name"], max_chars=200).strip()
        email = st.text_input("Email", user["email"]).strip()
        if not st.form_submit_button("Save"):
            return
    entered = {"name": name, "email": email}
    changed = {key: value for key, value in entered.items() if value != user[key]}
    if not changed:
        st.info("Nothing was changed.")
    elif not email:
        st.error("Enter an email address.")
    else:
        _update(user, "Saved", **changed)


def _edit_role(user: dict) -> None:
    roles = list(ROLES)
    role = st.radio(
        "Role",
        roles,
        index=roles.index(user["role"]),
        format_func=ROLES.get,
        captions=["Asks questions", "Also manages data, people and settings"],
        key=f"role-{user['id']}-{user['role']}",
        label_visibility="collapsed",
    )
    if role != user["role"] and st.button("Save role", type="primary"):
        _update(user, "Role changed", role=role)


def _set_password(user: dict) -> None:
    with st.form(f"password-{user['id']}", clear_on_submit=True, border=False):
        password = st.text_input("New password (10+ characters)", type="password")
        if not st.form_submit_button("Set password"):
            return
        if password:
            _update(user, "Password changed", password=password)
        else:
            st.error("Type the new password first.")


def _block_or_unblock(user: dict) -> None:
    if user["active"]:
        if st.button("Block"):
            _update(user, "Blocked", active=False)
    elif st.button("Unblock"):
        _update(user, "Unblocked", active=True)


def _update(user: dict, message: str, **fields) -> None:
    updated = call(lambda: client().users.update(user["id"], **fields), message)
    if updated:
        if is_me(user):
            st.session_state.user = {**current_user(), **fields}
        st.rerun()
