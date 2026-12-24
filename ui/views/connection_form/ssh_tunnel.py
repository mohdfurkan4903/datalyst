import streamlit as st

from ui.views.connection_form.secret_fields import password_field, text_file_field

DEFAULT_PORT = 22


def ssh_fields(key: str, current: dict) -> tuple[dict | None, list[str]]:
    """The tunnel, or None without one, and what is missing."""
    with st.expander("SSH tunnel", expanded=bool(current), key=f"{key}-ssh-open"):
        if not st.checkbox(
            "Connect through an SSH server (bastion or jump host)",
            value=bool(current),
            key=f"{key}-ssh",
        ):
            return None, []
        server, server_problems = _server_fields(key, current)
        if _signs_in_with_key(key, current):
            sign_in, sign_in_problems = _private_key_fields(key, current)
        else:
            sign_in, sign_in_problems = _password_field(key, current)
        host_key = _host_key_field(key, current.get("host_key_fingerprint"))
    return server | sign_in | host_key, sign_in_problems + server_problems


def _server_fields(key: str, current: dict) -> tuple[dict, list[str]]:
    host_column, port_column = st.columns([3, 1])
    host = host_column.text_input(
        "SSH host", value=current.get("host") or "", key=f"{key}-sshhost"
    ).strip()
    port = port_column.number_input(
        "SSH port",
        min_value=1,
        max_value=65535,
        value=int(current.get("port") or DEFAULT_PORT),
        key=f"{key}-sshport",
    )
    user = st.text_input(
        "SSH user", value=current.get("user") or "", key=f"{key}-sshuser"
    ).strip()
    problems = []
    if not host:
        problems.append("Enter the SSH host.")
    if not user:
        problems.append("Enter the SSH user.")
    return {"host": host, "port": int(port), "user": user}, problems


def _signs_in_with_key(key: str, current: dict) -> bool:
    has_only_password = current.get("has_password") and not current.get(
        "has_private_key"
    )
    method = st.radio(
        "SSH sign-in",
        ["key", "password"],
        index=1 if has_only_password else 0,
        format_func={"key": "Private key", "password": "Password"}.get,
        horizontal=True,
        key=f"{key}-sshauth",
    )
    return method == "key"


def _private_key_fields(key: str, current: dict) -> tuple[dict, list[str]]:
    is_saved = bool(current.get("has_private_key"))
    private_key = text_file_field(
        "Private key",
        f"{key}-sshkey",
        is_saved=is_saved,
        help="An OpenSSH or PEM private key (Ed25519, ECDSA or RSA).",
    )
    passphrase = password_field(
        "Key passphrase (if it has one)",
        f"{key}-sshpass",
        is_saved=bool(current.get("has_passphrase")),
    )
    sign_in = {"password": ""}  # removes a saved one
    if private_key is not None:
        sign_in["private_key"] = private_key
    if passphrase:
        sign_in["passphrase"] = passphrase
    is_missing = private_key is None and not is_saved
    return sign_in, ["Upload the SSH private key."] if is_missing else []


def _password_field(key: str, current: dict) -> tuple[dict, list[str]]:
    is_saved = bool(current.get("has_password"))
    password = password_field("SSH password", f"{key}-sshpw", is_saved=is_saved)
    sign_in = {"private_key": "", "passphrase": ""}  # removes saved ones
    if password:
        sign_in["password"] = password
    is_missing = not password and not is_saved
    return sign_in, ["Enter the SSH password."] if is_missing else []


def _host_key_field(key: str, saved_fingerprint: str | None) -> dict:
    """How the tunnel recognises the SSH server."""
    if saved_fingerprint:
        st.caption(f"Saved SSH server key: `{saved_fingerprint}`")
        is_forgotten = st.checkbox(
            "Forget it (the server was rebuilt): the next test saves the new one",
            key=f"{key}-forget",
        )
        return {"host_key": ""} if is_forgotten else {}
    host_key = st.text_input(
        "SSH server key (optional)",
        key=f"{key}-hostkey",
        placeholder="ssh-ed25519 AAAA...",
        help="The server's public key, from its known_hosts line or "
        "/etc/ssh/ssh_host_*_key.pub. Left empty, the first test saves the "
        "key the server presents; after that a different key is refused.",
    ).strip()
    return {"host_key": host_key} if host_key else {}
