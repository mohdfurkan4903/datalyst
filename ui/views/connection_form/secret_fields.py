"""Fields for secrets. A stored one is never shown, only that there is one."""

import streamlit as st


def password_field(label: str, key: str, *, is_saved: bool) -> str:
    """Empty when nothing was typed: a saved one is then kept."""
    return st.text_input(
        label,
        type="password",
        key=key,
        placeholder="Saved: leave empty to keep it" if is_saved else "",
    )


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
