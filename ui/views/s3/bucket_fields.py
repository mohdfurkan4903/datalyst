"""The settings of a bucket. ``saved`` is what is stored now, empty for a new one."""

from typing import NamedTuple

import streamlit as st

AMAZON, OTHER = "Amazon S3", "Other (Cloudflare R2, MinIO, …)"
SIGN_IN = {
    "keys": "Access key",
    "server": "This server's IAM role",
    "none": "None, the bucket is public",
}
ONLY_AMAZON_SIGN_IN = "server"


class Access(NamedTuple):
    """Where the bucket is and how to sign in: these decide which fields there are."""

    storage: str
    sign_in: str


def choose_access(saved: dict, form: str) -> Access:
    storage = st.radio(
        "Storage",
        [AMAZON, OTHER],
        index=1 if saved.get("endpoint") else 0,
        horizontal=True,
        key=f"{form}-storage",
    )
    ways = list(SIGN_IN)
    if storage == OTHER:
        ways.remove(ONLY_AMAZON_SIGN_IN)
    saved_way = saved.get("sign_in", "keys")
    sign_in = st.radio(
        "Sign-in",
        ways,
        index=ways.index(saved_way) if saved_way in ways else 0,
        format_func=SIGN_IN.get,
        horizontal=True,
        key=f"{form}-sign-in-{storage}",
    )
    return Access(storage, sign_in)


def bucket_fields(saved: dict, form: str, access: Access) -> dict:
    """The settings as the API takes them."""
    endpoint = _endpoint_field(saved, form) if access.storage == OTHER else None
    left, right = st.columns(2)
    bucket = left.text_input("Bucket", saved.get("bucket", ""), key=f"{form}-bucket")
    folder = right.text_input(
        "Folder",
        saved.get("folder", ""),
        placeholder="All files",
        help="Such as exports/sales. The folders in it are read too.",
        key=f"{form}-folder",
    )
    region = st.text_input(
        "Region",
        saved.get("region") or "",
        placeholder="Found automatically",
        help="Such as eu-west-1. Only needed if the bucket can't be found without.",
        key=f"{form}-region",
    )
    access_key = secret_key = None
    if access.sign_in == "keys":
        access_key, secret_key = _key_fields(saved, form)
    return {
        "bucket": bucket.strip(),
        "folder": folder.strip(),
        "region": region.strip() or None,
        "endpoint": endpoint,
        "sign_in": access.sign_in,
        "access_key": access_key,
        "secret_key": secret_key,
    }


def missing(settings: dict, access: Access) -> str | None:
    """What still has to be entered. Without an endpoint the key would go to Amazon."""
    if access.storage == OTHER and not settings["endpoint"]:
        return "Enter the endpoint, the address of your storage."
    return None if settings["bucket"] else "Enter the bucket."


def _endpoint_field(saved: dict, form: str) -> str:
    return st.text_input(
        "Endpoint",
        saved.get("endpoint") or "",
        placeholder="https://<account>.r2.cloudflarestorage.com",
        help="The address of the storage, without the bucket.",
        key=f"{form}-endpoint",
    ).strip()


def _key_fields(saved: dict, form: str) -> tuple[str, str | None]:
    """The access key and its secret. None instead of a secret keeps the stored one."""
    has_stored_secret = bool(saved.get("access_key"))
    left, right = st.columns(2)
    access_key = left.text_input(
        "Access key ID", saved.get("access_key") or "", key=f"{form}-access"
    ).strip()
    secret_key = right.text_input(
        "Secret access key",
        type="password",
        placeholder="Unchanged" if has_stored_secret else "",
        key=f"{form}-secret",
    ).strip()
    if has_stored_secret and not secret_key:
        return access_key, None
    return access_key, secret_key
