"""A bucket on S3 or similar storage as a data source: the form to add one, and what
was found in it."""

from collections.abc import Callable

import pandas as pd
import streamlit as st

from ui.design import ago, count, section
from ui.session import attempt, call, clear_form, client, form_key, needed
from ui.views import pdf

KIND = "s3"
AMAZON, OTHER = "Amazon S3", "Other (Cloudflare R2, MinIO, …)"
SIGN_IN = {
    "keys": "Access key",
    "server": "This server's IAM role",
    "none": "None, the bucket is public",
}


def add_form(policies: dict[str, str], added: Callable[[dict], None]) -> None:
    st.caption(
        "Ask questions about the CSV, Excel, Parquet and PDF files in a bucket. "
        "Datalyst keeps a copy and looks for new and changed files every 15 minutes. "
        "It never changes the bucket."
    )
    form = form_key("s3")
    storage, sign_in = _choices({}, form)
    # One form: all fields are sent together, so none is lost to a redrawn page.
    with st.form(form, border=False):
        name = st.text_input("Name", placeholder="Data lake", key=f"{form}-name")
        settings = _fields({}, form, storage, sign_in)
        policy = st.radio(
            "What may be sent to the AI model to describe tables",
            list(policies),
            format_func=policies.get,
            key=f"{form}-policy",
        )
        if not st.form_submit_button("Connect", type="primary"):
            return
    if not name.strip() or not settings["bucket"]:
        st.error("Give the source a name and enter the bucket.")
        return
    with st.spinner("Looking into the bucket…"):
        created = call(
            lambda: client().create_s3(
                name=name.strip(), llm_data_policy=policy, **settings
            )
        )
    if created:
        added(created)
        clear_form("s3")
        st.rerun()


def panel(source: dict) -> None:
    about = needed(lambda: client().source_s3(source["id"]))
    where = f"{about['bucket']}/{about['folder']}"
    section("Bucket", f"{where} · files fetched {ago(about['fetched_at'])}")
    if about["tables"]:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Table": t["table"],
                        "Made from": t["first"]
                        if t["files"] == 1
                        else f"{count(t['files'], 'file')}, such as {t['first']}",
                    }
                    for t in about["tables"]
                ]
            ),
            width="stretch",
            hide_index=True,
        )
    _pdfs(source, about["pdfs"])
    if about["problems"]:
        with st.expander(f"{count(len(about['problems']), 'file')} not read"):
            st.dataframe(
                pd.DataFrame(
                    [{"File": p["key"], "Why": p["problem"]} for p in about["problems"]]
                ),
                width="stretch",
                hide_index=True,
            )
    with st.expander("Change the bucket or the sign-in", key=f"s3-{source['id']}"):
        _change(source, about)


def _pdfs(source: dict, pdfs: list[dict]) -> None:
    """The tables of a PDF are only added once a person has checked them."""
    pdf.review(KIND, _add_checked)
    if not pdfs:
        return
    waiting = [p["key"] for p in pdfs if not p["checked"]]
    if waiting:
        st.info(f"{count(len(waiting), 'PDF')} to check before the tables can be used.")
    # Those already checked too: maybe a table was left out.
    keys = waiting + [p["key"] for p in pdfs if p["checked"]]
    with st.container(horizontal=True, vertical_alignment="bottom"):
        key = st.selectbox(
            "PDF",
            keys,
            format_func=lambda k: k if k in waiting else f"{k} (checked)",
            key=f"s3-pdf-{source['id']}",
        )
        if not st.button("Check tables", key=f"s3-check-{source['id']}"):
            return
    content = call(lambda: client().s3_pdf(source["id"], key))
    if content:
        version = next(p["version"] for p in pdfs if p["key"] == key)
        pdf.start(
            [(key.rsplit("/", 1)[-1], content)],
            kind=KIND,
            source=source["id"],
            key=key,
            version=version,
            policy=source["llm_data_policy"],
        )
        st.rerun()


def _add_checked(files: list[tuple[str, bytes]], about: dict) -> str | None:
    _, error = attempt(
        lambda: client().add_s3_pdf(
            about["source"], about["key"], about["version"], *files[0]
        )
    )
    return error


def _change(source: dict, about: dict) -> None:
    form = form_key(f"s3-{source['id']}")
    storage, sign_in = _choices(about, form)
    with st.form(form, border=False):
        settings = _fields(about, form, storage, sign_in)
        if not st.form_submit_button("Save", type="primary"):
            return
    with st.spinner("Looking into the bucket…"):
        saved = call(lambda: client().change_s3(source["id"], **settings), "Saved")
    if saved:
        clear_form(f"s3-{source['id']}")
        st.rerun()


def _choices(now: dict, form: str) -> tuple[str, str]:
    """Where the bucket is and how to sign in: these decide which fields there are."""
    storage = st.radio(
        "Storage",
        [AMAZON, OTHER],
        index=1 if now.get("endpoint") else 0,
        horizontal=True,
        key=f"{form}-storage",
    )
    ways = [w for w in SIGN_IN if storage == AMAZON or w != "server"]
    before = now.get("sign_in", "keys")
    sign_in = st.radio(
        "Sign-in",
        ways,
        index=ways.index(before) if before in ways else 0,
        format_func=SIGN_IN.get,
        horizontal=True,
        key=f"{form}-sign-in-{storage}",
    )
    return storage, sign_in


def _fields(now: dict, form: str, storage: str, sign_in: str) -> dict:
    endpoint = None
    if storage == OTHER:
        endpoint = st.text_input(
            "Endpoint",
            now.get("endpoint") or "",
            placeholder="https://<account>.r2.cloudflarestorage.com",
            help="The address of the storage, without the bucket.",
            key=f"{form}-endpoint",
        ).strip()
    left, right = st.columns(2)
    bucket = left.text_input("Bucket", now.get("bucket", ""), key=f"{form}-bucket")
    folder = right.text_input(
        "Folder",
        now.get("folder", ""),
        placeholder="All files",
        help="Such as exports/sales. The folders in it are read too.",
        key=f"{form}-folder",
    )
    region = st.text_input(
        "Region",
        now.get("region") or "",
        placeholder="Found automatically",
        help="Such as eu-west-1. Only needed if the bucket can't be found without.",
        key=f"{form}-region",
    )
    access_key = secret_key = None
    if sign_in == "keys":
        left, right = st.columns(2)
        access_key = left.text_input(
            "Access key ID", now.get("access_key") or "", key=f"{form}-access"
        ).strip()
        stored = bool(now.get("access_key"))
        secret_key = right.text_input(
            "Secret access key",
            type="password",
            placeholder="Unchanged" if stored else "",
            key=f"{form}-secret",
        ).strip()
        if stored and not secret_key:
            secret_key = None  # keeps the stored one
    return {
        "bucket": bucket.strip(),
        "folder": folder.strip(),
        "region": region.strip() or None,
        "endpoint": endpoint,
        "sign_in": sign_in,
        "access_key": access_key,
        "secret_key": secret_key,
    }
