import pandas as pd
import streamlit as st

from ui.design import (
    ago,
    back,
    file_size,
    nothing_yet,
    page_title,
    row,
    rows,
    section,
    written,
)
from ui.session import (
    attempt,
    call,
    clear_form,
    client,
    current_user,
    form_key,
    is_admin,
    needed,
    source_label,
    succeeded,
    upload_limit_mb,
    user_names,
)
from ui.views import pdf, s3, sheets
from ui.views.connection_form import connection_form

POLICIES = {
    "rows": "Statistics, common values and a few sample rows (best descriptions)",
    "stats": "Statistics and common values, no rows",
    "names": "Table and column names only, no data",
}
FILE_TYPES = ["csv", "tsv", "txt", "xlsx", "xlsm", "parquet", "parq", "pq", "pdf"]
DATABASE_TYPES = ["sqlite", "sqlite3", "db", "db3"]
# Kinds of source people make themselves, and what to call them.
UPLOADS = {
    "files": "Uploaded files",
    "sqlite-upload": "Uploaded SQLite database",
    "google-sheets": "Google Sheets",
    "s3": "S3 bucket",
}
ADD = "add"


def render() -> None:
    """The list of sources, or one of them, or the form to add one."""
    sources = needed(client().sources.all)
    view = st.session_state.get("data_view")
    for note in st.session_state.pop("upload_notes", None) or []:
        st.warning(written(note))
    if view == ADD:
        back("All data", _show, None)
        page_title("Add data")
        _add_source()
        return
    source = next((s for s in sources if s["id"] == view and _manages(s)), None)
    if source is not None:
        back("All data", _show, None)
        page_title(source_label(source), _about(source, {}))
        _manage(source) if is_admin() else _manage_own(source)
        return
    _list(sources)


def _show_add() -> None:
    _show(ADD)


def _show(view: int | str | None) -> None:
    st.session_state.data_view = view


def _manages(source: dict) -> bool:
    """Admins manage every source; users the files they uploaded."""
    mine = source.get("owner_id") == current_user().get("id")
    return is_admin() or (source["kind"] in UPLOADS and mine)


def _list(sources: list[dict]) -> None:
    page_title(
        "Data",
        "The databases and files you can ask about.",
        action="Add data",
        on_action=_show_add,
    )
    if not sources:
        nothing_yet(
            "Add your first database, upload a file, or connect a Google Sheet or an S3 "
            "bucket."
            if is_admin()
            else "Upload a CSV, Excel, Parquet, PDF or SQLite file, or connect a "
            "Google Sheet, to ask about it."
        )
        return
    owners = user_names() if is_admin() else {}
    with rows("sources"):
        for source in sources:
            with row(
                f"source-{source['id']}",
                source_label(source),
                _about(source, owners),
                source["status"],
            ):
                if _manages(source):
                    st.button(
                        "Manage",
                        key=f"manage-{source['id']}",
                        on_click=_show,
                        args=(source["id"],),
                    )


def _about(source: dict, owners: dict[int, str]) -> str:
    """What it is and who can use it, in a few words."""
    kind = UPLOADS.get(source["kind"], "Database")
    if not is_admin():
        return f"{kind} · only you and admins" if _manages(source) else kind
    access = "everyone" if source.get("open_to_all") else "selected people"
    owner = owners.get(source.get("owner_id"))
    return f"{kind} · {access}" + (f" · added by {owner}" if owner else "")


def _manage_own(source: dict) -> None:
    if source.get("status_detail"):
        st.error(written(source["status_detail"]))
    elif source["status"] == "new":
        st.info("Datalyst is reading your data. It is ready to ask about in a minute.")
    upload_panel(source)
    with st.popover("Delete from Datalyst"):
        st.write(
            f"Delete **{source['name']}** from Datalyst? You can no longer ask "
            "about it."
        )
        if st.button(
            "Delete", type="primary", key=f"delete-mine-{source['id']}"
        ) and succeeded(lambda: client().sources.delete(source["id"]), "Deleted"):
            _show(None)
            st.rerun()


def _manage(source: dict) -> None:
    status = needed(lambda: client().sources.status(source["id"]))
    info = status.get("source", source)
    if info.get("status_detail"):
        st.error(written(info["status_detail"]))
    if status and not status.get("workers"):
        st.warning(
            "The background worker is not running, so new tables and schema "
            "changes are not picked up."
        )

    with st.container(horizontal=True, vertical_alignment="center"):
        # Google Sheets have a button of their own, which waits for the result.
        if source["kind"] != sheets.KIND and st.button(
            "Check for changes", icon=":material/sync:"
        ):
            call(lambda: client().sources.sync(source["id"]), "Checking for changes")
        st.caption(f"Last checked {ago(info.get('last_checked_at'))}")

    if source["kind"] in UPLOADS:
        upload_panel(source)
    _access(source)

    if source["kind"] not in UPLOADS:
        _edit_connection(source)

    with st.expander("Privacy"), st.form(f"edit-{source['id']}", border=False):
        policy = st.radio(
            "What may be sent to the AI model to describe tables",
            list(POLICIES),
            index=list(POLICIES).index(source["llm_data_policy"]),
            format_func=POLICIES.get,
        )
        if st.form_submit_button("Save") and call(
            lambda: client().sources.update(source["id"], llm_data_policy=policy),
            "Saved",
        ):
            st.rerun()

    section("Delete", "The original data is never touched.")
    with st.popover("Delete from Datalyst"):
        st.write("Delete this and everything Datalyst learned about it?")
        if st.button(
            "Delete", type="primary", key=f"delete-{source['id']}"
        ) and succeeded(lambda: client().sources.delete(source["id"]), "Deleted"):
            _show(None)
            st.rerun()


def _edit_connection(source: dict) -> None:
    # Keyed, so it stays open while the form reruns on each choice.
    with st.expander("Connection", key=f"conn-open-{source['id']}"):
        current = call(lambda: client().sources.connection(source["id"]))
        if current is None:
            return
        key = f"conn-{source['id']}"
        connection, problems = connection_form(key, current)
        test, save, _ = st.columns([1, 1, 2])
        if test.button("Test connection", key=f"{key}-test", width="stretch"):
            _show_test(connection, problems, source["id"])
        if save.button(
            "Test and save", type="primary", key=f"{key}-save", width="stretch"
        ):
            if problems:
                st.error(" ".join(problems))
            elif call(
                lambda: client().sources.update(source["id"], connection=connection),
                "Connection saved",
            ):
                st.rerun()


def _show_test(connection: dict, problems: list[str], source_id: int | None) -> None:
    if problems:
        st.error(" ".join(problems))
        return
    result = call(lambda: client().sources.test_connection(connection, source_id))
    if result is None:
        return
    ssh = (result.get("connection") or {}).get("ssh") or {}
    message = "Connected."
    if ssh.get("host_key_fingerprint") and not connection.get("ssh", {}).get(
        "host_key"
    ):
        message += (
            f" The SSH server's key is `{ssh['host_key_fingerprint']}`. Datalyst "
            "keeps it when you save, and refuses a server with a different key."
        )
    st.success(message)


def upload_panel(source: dict) -> None:
    if source["kind"] == "files":
        files_panel(source)
    elif source["kind"] == sheets.KIND:
        sheets.panel(source)
    elif source["kind"] == s3.KIND:
        s3.panel(source)
    else:
        database_panel(source)


def database_panel(source: dict) -> None:
    saved = call(lambda: client().files.database(source["id"]))
    section("Database file")
    if saved:
        st.caption(
            f"{file_size(saved['size_bytes'])}, uploaded {ago(saved['updated_at'])}. This is a copy: upload the file "
            "again to bring in newer data. Close the program that uses it first, "
            "or its latest changes may be missing."
        )
    with st.form(f"replace-db-{source['id']}", clear_on_submit=True, border=False):
        upload = st.file_uploader(
            "Replace with a newer copy",
            type=DATABASE_TYPES,
            max_upload_size=upload_limit_mb(),
        )
        # Only on the click: the file is still there when the page is drawn again.
        if not st.form_submit_button("Replace"):
            return
        if upload is None:
            st.error("Choose a file first.")
        elif call(
            lambda: client().files.replace_database(
                source["id"], upload.name, upload.getvalue()
            ),
            "Database replaced",
        ):
            st.rerun()


def files_panel(source: dict) -> None:
    files = needed(lambda: client().files.all(source["id"]))
    section(
        "Files",
        "Each CSV or Parquet file, each sheet of an Excel workbook with several sheets, "
        "and each table of a PDF is a table. Uploading one with the same name replaces "
        "that table.",
    )
    if files:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Table": f["table"],
                        "Size": file_size(f["size_bytes"]),
                        "Updated": ago(f["updated_at"]),
                    }
                    for f in files
                ]
            ),
            width="stretch",
            hide_index=True,
        )
        with st.popover("Remove a table"):
            table = st.selectbox("Table", [f["table"] for f in files])
            if st.button(
                "Remove table", type="primary", key=f"remove-file-{source['id']}"
            ) and succeeded(
                lambda: client().files.delete(source["id"], table), "Removed"
            ):
                st.rerun()
    pdf.review("add", _add_checked)
    with st.form(f"add-file-{source['id']}", clear_on_submit=True, border=False):
        upload = st.file_uploader(
            "Add a file", type=FILE_TYPES, max_upload_size=upload_limit_mb()
        )
        # Only on the click: the file is still there when the page is drawn again.
        if not st.form_submit_button("Upload"):
            return
        if upload is None:
            st.error("Choose a file first.")
        elif pdf.is_pdf(upload.name):
            files = [(upload.name, upload.getvalue())]
            pdf.start(
                files,
                kind="add",
                source=source["id"],
                policy=source["llm_data_policy"],
            )
            st.rerun()
        elif added := call(
            lambda: client().files.add(source["id"], upload.name, upload.getvalue()),
            "File added",
        ):
            st.session_state.upload_notes = [n for t in added for n in t["notes"]]
            st.rerun()


def _access(source: dict) -> None:
    access = call(lambda: client().sources.access(source["id"]))
    users = [u for u in needed(client().users.all) if u["role"] != "admin"]
    if access is None:
        return
    section("Who can use it")
    # Not a form: the people are only asked for when access is limited.
    with st.container():
        everyone = st.radio(
            "Access",
            [True, False],
            index=0 if access["open_to_all"] else 1,
            format_func=lambda open_: "Everyone" if open_ else "Only some people",
            horizontal=True,
            label_visibility="collapsed",
            key=f"access-{source['id']}",
        )
        by_label = {f"{u['name'] or u['email']} ({u['email']})": u["id"] for u in users}
        before = [k for k, v in by_label.items() if v in access["user_ids"]]
        chosen = before
        if not everyone:
            chosen = st.multiselect(
                "People",
                list(by_label),
                default=before,
                key=f"access-people-{source['id']}",
                placeholder="Choose people",
                help="Admins can always use everything.",
            )
        changed = everyone != access["open_to_all"] or set(chosen) != set(before)
        if changed and st.button("Save access", type="primary"):
            saved = call(
                lambda: client().sources.set_access(
                    source["id"], everyone, [by_label[k] for k in chosen]
                ),
                "Access saved",
            )
            if saved:
                st.rerun()


def _add_source() -> None:
    if is_admin():
        database, upload, google, bucket = st.tabs(
            ["Database", "Upload a file", "Google Sheets", "S3 bucket"]
        )
        with database:
            _add_database()
        with bucket:
            s3.add_form(POLICIES, _added)
    else:
        upload, google = st.tabs(["Upload a file", "Google Sheets"])
    with upload:
        upload_form()
    with google:
        sheets.add_form(POLICIES, _added)


def upload_form() -> None:
    pdf.review("new", _create_checked)
    form = form_key("upload-source")
    with st.form(form, border=False):
        st.caption(
            "Upload a CSV, Excel, Parquet, PDF or SQLite file to ask questions about it. "
            "You can add more files to the source afterwards, except to a SQLite "
            "database, which is a source of its own."
        )
        name = st.text_input("Name", placeholder="Sales 2024", key=f"{form}-name")
        file = st.file_uploader(
            "CSV, Excel, Parquet, PDF or SQLite file",
            type=[*FILE_TYPES, *DATABASE_TYPES],
            max_upload_size=upload_limit_mb(),
        )
        policy = st.radio(
            "What may be sent to the AI model to describe tables",
            list(POLICIES),
            format_func=POLICIES.get,
            key=f"{form}-policy",
        )
        if st.form_submit_button("Upload and add", type="primary"):
            if not name.strip() or file is None:
                st.error("Give the source a name and choose a file.")
                return
            if pdf.is_pdf(file.name):
                files = [(file.name, file.getvalue())]
                pdf.start(files, kind="new", name=name.strip(), policy=policy)
                st.rerun()
            created = call(
                lambda: client().files.upload_as_source(
                    name.strip(), file.name, file.getvalue(), policy
                ),
            )
            if created:
                _added(created)
                clear_form("upload-source")
                st.rerun()


def _create_checked(files: list[tuple[str, bytes]], about: dict) -> str | None:
    """A new source with the tables approved from a PDF."""
    created, error = attempt(
        lambda: client().files.upload_as_source(
            about["name"], *files[0], about["policy"]
        )
    )
    if created:
        _added(created)
        clear_form("upload-source")
    return error


def _add_checked(files: list[tuple[str, bytes]], about: dict) -> str | None:
    added, error = attempt(lambda: client().files.add(about["source"], *files[0]))
    if added:
        st.session_state.upload_notes = [n for t in added for n in t["notes"]]
        st.toast("Tables added")
    return error


def _added(source: dict) -> None:
    # The name can differ from what was typed: "Sales 2024" is kept as "sales-2024".
    st.session_state.upload_notes = source.get("notes")
    st.toast(f"Added as **{source['name']}**; its tables appear within a minute")
    _show(None)


def _add_database() -> None:
    st.caption(
        "Use a database login that can only read. Datalyst blocks writes too, "
        "but a read-only login is the strongest guarantee."
    )
    form = form_key("add")
    name = st.text_input("Name", placeholder="Sales", key=f"{form}-name")
    connection, problems = connection_form(form)
    policy = st.radio(
        "What may be sent to the AI model to describe tables",
        list(POLICIES),
        format_func=POLICIES.get,
        key=f"{form}-policy",
    )
    test, add, _ = st.columns([1, 1, 2])
    if test.button("Test connection", key="add-test", width="stretch"):
        _show_test(connection, problems, None)
    if add.button("Test and add", type="primary", key="add-go", width="stretch"):
        if not name.strip():
            problems = ["Give the source a name.", *problems]
        if problems:
            st.error(" ".join(problems))
            return
        created = call(
            lambda: client().sources.create(
                name=name.strip(), connection=connection, llm_data_policy=policy
            ),
        )
        if created:
            _added(created)
            clear_form("add")  # the password too
            st.rerun()
