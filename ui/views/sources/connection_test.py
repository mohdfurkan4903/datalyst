import streamlit as st

from ui.session import call, client


def show_connection_test(
    connection: dict, problems: list[str], source_id: int | None = None
) -> None:
    """``problems`` is what is missing in the form. With ``source_id``, the server
    fills in the passwords and keys it has stored for that source."""
    if problems:
        st.error(" ".join(problems))
        return
    result = call(lambda: client().sources.test_connection(connection, source_id))
    if result is None:
        return
    message = "Connected."
    new_key = _new_ssh_server_key(connection, result)
    if new_key:
        message += (
            f" The SSH server's key is `{new_key}`. Datalyst "
            "keeps it when you save, and refuses a server with a different key."
        )
    st.success(message)


def _new_ssh_server_key(connection: dict, result: dict) -> str | None:
    """The key the SSH server showed, unless the person entered it."""
    if connection.get("ssh", {}).get("host_key"):
        return None
    tested_ssh = (result.get("connection") or {}).get("ssh") or {}
    return tested_ssh.get("host_key_fingerprint")
