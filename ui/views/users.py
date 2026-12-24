import streamlit as st

from ui.design import ago, back, page_title, plain, row, rows, section
from ui.session import (
    call,
    clear_form,
    client,
    current_user,
    form_key,
    needed,
    succeeded,
)

ROLES = {"analyst": "User", "admin": "Admin"}


def render() -> None:
    users = needed(client().users.all)
    chosen = st.session_state.get("person_view")
    user = next((u for u in users if u["id"] == chosen), None)
    if user is not None:
        back("All people", _show, None)
        _person(user)
        return
    if page_title(
        "People",
        "Who can sign in. Users ask questions; admins also manage data, people and "
        "settings.",
        action="Add person",
    ):
        add_person()
    with rows("people"):
        for user in users:
            _row(user)


def _show(user_id: int | None) -> None:
    st.session_state.person_view = user_id


def _row(user: dict) -> None:
    you = " (you)" if _is_me(user) else ""
    about = [ROLES.get(user["role"], user["role"])]
    if user["name"]:
        about.insert(0, user["email"])
    seen = user.get("last_login_at")
    about.append(f"signed in {ago(seen)}" if seen else "never signed in")
    with row(
        f"person-{user['id']}",
        (user["name"] or user["email"]) + you,
        " · ".join(about),
        None if user["active"] else "blocked",
    ):
        st.button(
            "Manage",
            key=f"manage-person-{user['id']}",
            on_click=_show,
            args=(user["id"],),
        )


def _is_me(user: dict) -> bool:
    return user["id"] == current_user().get("id")


def _person(user: dict) -> None:
    page_title(user["name"] or user["email"], user["email"])
    if _is_me(user):
        st.info(
            "This is you. Change your own password from the menu with your name; "
            "another admin can change your role or remove you."
        )
        return

    section("Role")
    role = st.radio(
        "Role",
        list(ROLES),
        index=list(ROLES).index(user["role"]),
        format_func=ROLES.get,
        captions=["Asks questions", "Also manages data, people and settings"],
        key=f"role-{user['id']}-{user['role']}",
        label_visibility="collapsed",
    )
    if role != user["role"] and st.button("Save role", type="primary"):
        _update(user, "Role changed", role=role)

    section("New password", "Give it to them yourself: Datalyst sends no email.")
    with st.form(f"password-{user['id']}", clear_on_submit=True, border=False):
        password = st.text_input("New password (10+ characters)", type="password")
        if st.form_submit_button("Set password"):
            if password:
                _update(user, "Password changed", password=password)
            else:
                st.error("Type the new password first.")

    section("Access", "Someone who is blocked is signed out at once.")
    with st.container(horizontal=True):
        if user["active"]:
            if st.button("Block"):
                _update(user, "Blocked", active=False)
        elif st.button("Unblock"):
            _update(user, "Unblocked", active=True)
        with st.popover("Remove"):
            st.write("Remove this person? This cannot be undone.")
            uploads = [
                s["name"]
                for s in needed(client().sources.all)
                if s["owner_id"] == user["id"]
                and s["kind"] in ("files", "sqlite-upload", "google-sheets")
                and not s["open_to_all"]
            ]
            if uploads:
                names = ", ".join(plain(name) for name in uploads)
                st.warning(
                    f"Their uploaded files are deleted too, for everyone who uses "
                    f"them: **{names}**. To keep a source, first open it to everyone "
                    "on the Data page."
                )
            if st.button(
                "Remove person", type="primary", key=f"remove-{user['id']}"
            ) and succeeded(lambda: client().users.delete(user["id"]), "Removed"):
                _show(None)
                st.rerun()


def _update(user: dict, message: str, **fields) -> None:
    if call(lambda: client().users.update(user["id"], **fields), message):
        st.rerun()


@st.dialog("Add person")
def add_person() -> None:
    with st.form(form_key("add-user"), border=False):
        name = st.text_input("Name")
        email = st.text_input("Email")
        password = st.text_input(
            "Password (10+ characters)",
            type="password",
            help="Give it to them yourself. They can change it after signing in.",
        )
        role = st.radio("Role", list(ROLES), format_func=ROLES.get, horizontal=True)
        if st.form_submit_button("Add person", type="primary"):
            if not email.strip() or not password:
                st.error("Enter the person's email and a password.")
                return
            created = call(
                lambda: client().users.create(
                    email=email, name=name, password=password, role=role
                ),
                "Added",
            )
            if created:
                clear_form("add-user")
                st.rerun()
