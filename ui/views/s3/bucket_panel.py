import pandas as pd
import streamlit as st

from ui.design import ago, count, plain, section
from ui.session import call, clear_form, client, form_key, needed
from ui.views.s3.bucket_fields import bucket_fields, choose_access, missing
from ui.views.s3.bucket_pdfs import show_pdfs

KIND = "s3"


def panel(source: dict) -> None:
    about = needed(lambda: client().s3.about(source["id"]))
    where = f"{about['bucket']}/{about['folder']}"
    fetched_at = about["fetched_at"]
    fetched = (
        f"files fetched {ago(fetched_at)}" if fetched_at else "files not fetched yet"
    )
    section("Bucket", f"{where} · {fetched}")
    if about.get("has_earlier_tables"):
        st.info("Until the files are here, answers come from the earlier tables:")
    if about["tables"]:
        _show_tables(about["tables"])
    show_pdfs(source, about["pdfs"])
    if about["problems"]:
        _show_problems(about["problems"])
    with st.expander("Change the bucket or the sign-in", key=f"s3-{source['id']}"):
        _change_form(source["id"], about)


def _show_tables(tables: list[dict]) -> None:
    rows = [
        {"Table": table["table"], "Made from": _made_from(table)} for table in tables
    ]
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
    for table in tables:
        if table["note"]:
            st.warning(f"**{plain(table['table'])}:** {plain(table['note'])}")


def _made_from(table: dict) -> str:
    if table["files"] == 1:
        return table["first"]
    return f"{count(table['files'], 'file')}, such as {table['first']}"


def _show_problems(problems: list[dict]) -> None:
    rows = [{"File": file["key"], "Why": file["problem"]} for file in problems]
    with st.expander(f"{count(len(problems), 'file')} not read"):
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)


def _change_form(source_id: int, about: dict) -> None:
    form_name = f"s3-{source_id}"
    form = form_key(form_name)
    access = choose_access(about, form)
    with st.form(form, border=False):
        settings = bucket_fields(about, form, access)
        if not st.form_submit_button("Save", type="primary"):
            return
    if problem := missing(settings, access):
        st.error(problem)
        return
    with st.spinner("Looking into the bucket…"):
        saved = call(lambda: client().s3.change(source_id, **settings), "Saved")
    if saved:
        clear_form(form_name)
        st.rerun()
