"""Fields for secrets. A stored one is never shown, only that there is one."""

import streamlit as st


def secret_field(label: str, key: str, **options) -> str:
    """WARNING: ``live`` must stay. Without it, Streamlit forgets what was typed when
    the Tab key moves on to the button that shows the password. Forms don't need it."""
    return st.text_input(label, type="password", key=key, live=True, **options)


def password_field(label: str, key: str, *, is_saved: bool) -> str:
    """Empty when nothing was typed: a saved one is then kept."""
    placeholder = "Saved: leave empty to keep it" if is_saved else ""
    return secret_field(label, key, placeholder=placeholder)


def text_file_field(
    label: str,
    key: str,
    *,
    is_saved: bool,
    file_types: list[str] | None = None,
    help: str | None = None,
) -> str | None:
    """The file's text; None when nothing was uploaded."""
    file = st.file_uploader(
        f"{label} (saved: upload to replace)" if is_saved else label,
        type=file_types,
        key=key,
        max_upload_size=1,  # MB: certificates and keys are a few KB
        help=help,
    )
    return None if file is None else file.getvalue().decode("utf-8", "replace")
