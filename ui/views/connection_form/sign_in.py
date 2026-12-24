import streamlit as st

from ui.views.connection_form.databases import ANY_CLOUD, database_of
from ui.views.connection_form.secret_fields import password_field

PASSWORD = "password"


def sign_in_fields(key: str, current: dict, kind: str, *, asks_password: bool) -> dict:
    """The part of the connection that says how to sign in."""
    needs = database_of(kind)
    cloud = current.get("cloud_auth") or {}
    method = _method_field(key, kind, cloud.get("provider", PASSWORD))
    if method == PASSWORD:
        is_saved = bool(current.get("has_password"))
        return _password_fields(key, is_saved) if asks_password else {}

    cloud_auth = {"provider": method}
    if method == "aws" and needs.asks_aws_region:
        region = _aws_region_field(key, cloud.get("region"))
        if region:
            cloud_auth["region"] = region
    return {"password": "", "cloud_auth": cloud_auth}  # the token is the password


def _method_field(key: str, kind: str, saved_method: str) -> str:
    labels = database_of(kind).sign_in_methods
    methods = list(labels)
    # Databases with the same choices share the widget. The others need their own:
    # a kept one would show a choice they don't have.
    widget = "other" if labels is ANY_CLOUD else kind
    return st.selectbox(
        "Sign in with",
        methods,
        index=methods.index(saved_method) if saved_method in methods else 0,
        format_func=labels.get,
        key=f"{key}-signin-{widget}",
        help="Cloud sign-in uses this server's own cloud identity (instance role, "
        "managed identity or service account) to get a short-lived token, so no "
        "password is stored. The database user must be set up for it.",
    )


def _password_fields(key: str, is_saved: bool) -> dict:
    password = password_field("Password", f"{key}-password", is_saved=is_saved)
    if password:
        return {"password": password}
    if is_saved and st.checkbox("Remove the saved password", key=f"{key}-nopw"):
        return {"password": ""}
    return {}


def _aws_region_field(key: str, saved: str | None) -> str:
    return st.text_input(
        "AWS region (optional)",
        value=saved or "",
        placeholder="worked out from an RDS host name, e.g. eu-west-1",
        key=f"{key}-region",
    ).strip()
