import streamlit as st

from ui.views.connection_form.address import address_fields, url_field
from ui.views.connection_form.databases import SQLITE, kind_of
from ui.views.connection_form.encryption import encryption_fields
from ui.views.connection_form.sign_in import sign_in_fields
from ui.views.connection_form.ssh_tunnel import ssh_fields


def connection_form(key: str, current: dict | None = None) -> tuple[dict, list[str]]:
    """Draw the fields. Returns the connection to send and what is missing."""
    current = current or {}
    way_to_enter = st.radio(
        "Enter the connection as",
        ["fields", "url"],
        format_func={"fields": "Separate fields", "url": "Connection URL"}.get,
        horizontal=True,
        key=f"{key}-how",
    )
    if way_to_enter == "url":
        connection, problems = url_field(key, is_saved=bool(current))
    else:
        connection, problems = address_fields(key, current)

    entered_kind = kind_of(connection.get("url") or "")
    kind = entered_kind or kind_of(current.get("kind") or "")
    if kind == SQLITE:
        return connection, problems
    if way_to_enter == "url":  # with its password in it, if it has one
        connection |= sign_in_fields(key, current, kind, asks_password=False)

    tls = encryption_fields(key, current.get("tls") or {}, kind)
    if tls is not None:
        connection["tls"] = tls
    ssh, ssh_problems = ssh_fields(key, current.get("ssh") or {})
    if ssh is not None:
        connection["ssh"] = ssh
    return connection, problems + ssh_problems
