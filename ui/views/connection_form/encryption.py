from collections.abc import Iterable

import streamlit as st

from ui.views.connection_form.databases import Database, database_of
from ui.views.connection_form.secret_fields import text_file_field

CERTIFICATE_FILES = ["pem", "crt", "cer", "key"]
CERTIFICATE_LABELS = {
    "ca_cert": "CA certificate",
    "client_cert": "Client certificate",
    "client_key": "Client key",
}
CLIENT_CERTIFICATE = ("client_cert", "client_key")


def encryption_fields(key: str, current: dict, kind: str) -> dict | None:
    """The TLS settings to send. None: nothing saved and nothing chosen."""
    needs = database_of(kind)
    with st.expander("Encryption (TLS)", expanded=bool(current), key=f"{key}-tls-open"):
        mode = _mode_field(key, needs, saved_mode=current.get("mode") or "")
        if needs.tls_port_hint and mode not in ("", "disable"):
            st.caption(needs.tls_port_hint)
        certificates = _certificate_fields(key, current, mode, needs)
    if not current and not mode and not certificates:
        return None
    return {"mode": mode or None, **certificates}


def _mode_field(key: str, needs: Database, saved_mode: str) -> str:
    labels = dict(needs.tls_modes)
    if not needs.can_encrypt_if_offered and saved_mode != "prefer":
        del labels["prefer"]
    modes = list(labels)
    return st.selectbox(
        "Mode",
        modes,
        index=modes.index(saved_mode),
        format_func=labels.get,
        key=f"{key}-tlsmode",
        help="Verify modes use your operating system's trusted CAs when no CA "
        "certificate is uploaded. Cloud databases need their provider's CA "
        "bundle (for example the Amazon RDS one).",
    )


def _certificate_fields(key: str, current: dict, mode: str, needs: Database) -> dict:
    """The certificates that change; saved ones that are of no use are removed."""
    if mode == "disable":
        return _removed(current, CERTIFICATE_LABELS)
    changes = _certificate_field(key, "ca_cert", current)
    if not needs.takes_client_certificates:
        return changes | _removed(current, CLIENT_CERTIFICATE)
    st.caption("For servers that ask clients for a certificate:")
    for name in CLIENT_CERTIFICATE:
        changes |= _certificate_field(key, name, current)
    return changes


def _removed(current: dict, names: Iterable[str]) -> dict:
    return {name: "" for name in names if current.get(f"has_{name}")}


def _certificate_field(key: str, name: str, current: dict) -> dict:
    label = CERTIFICATE_LABELS[name]
    is_saved = bool(current.get(f"has_{name}"))
    text = text_file_field(
        label, f"{key}-{name}", is_saved=is_saved, file_types=CERTIFICATE_FILES
    )
    if text is not None:
        return {name: text}
    if is_saved and st.checkbox(
        f"Remove the saved {label.lower()}", key=f"{key}-rm-{name}"
    ):
        return {name: ""}
    return {}
