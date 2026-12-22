import pandas as pd
import streamlit as st

from ui.session import (
    call,
    clear_form,
    client,
    current_user,
    form_key,
    is_admin,
    source_label,
    succeeded,
    upload_limit_mb,
    user_names,
)
from ui.sidebar import plain
from ui.views.connection_form import connection_form

POLICIES = {
    "rows": "Statistics, common values and a few sample rows (best descriptions)",
    "stats": "Statistics and common values, no rows",
    "names": "Table and column names only, no data",
}
FILE_TYPES = ["csv", "tsv", "txt", "xlsx", "xlsm", "parquet", "parq", "pq"]
DATABASE_TYPES = ["sqlite", "sqlite3", "db", "db3"]
# Kinds of source made by uploading, and what to call them.
UPLOADS = {"files": "Uploaded files", "sqlite-upload": "Uploaded SQLite database"}
STATUS = {
    "ready": "🟢 Ready",
    "error": "🔴 Error",
    "new": "🟡 New",
    "syncing": "🟡 Syncing",
}


ADD = "add"


def render() -> None:
    """The list of sources, or one of them, or the form to add one."""
    sources = call(client().sources) or []
    view = st.session_state.get("data_view")
    if view == ADD:
        _back("Add data")
        _add_source()
        return
    source = next((s for s in sources if s["id"] == view and _manages(s)), None)
    if source is not None:
        _back(source_label(source))
        _manage(source) if is_admin() else _manage_own(source)
        return
    _list(sources)


def _show(view: int | str | None) -> None:
    st.session_state.data_view = view


def _back(title: str) -> None:
    st.button(
        "All data",
        icon=":material/arrow_back:",
        type="tertiary",
        on_click=_show,
        args=(None,),
    )
    st.title(plain(title), anchor=False)


def _manages(source: dict) -> bool:
    """Admins manage every source; users the files they uploaded."""
    mine = source.get("owner_id") == current_user().get("id")
    return is_admin() or (source["kind"] in UPLOADS and mine)


def _list(sources: list[dict]) -> None:
    with st.container(
        horizontal=True,
        horizontal_alignment="distribute",
        vertical_alignment="center",
    ):
        st.title("Data", width="content")
        st.button(
            "Add data",
            icon=":material/add:",
            type="primary",
            on_click=_show,
            args=(ADD,),
        )
    if not sources:
        st.info(
            "Add your first database, or upload a file."
            if is_admin()
            else "Upload a CSV, Excel, Parquet or SQLite file to ask about it."
        )
        return
    owners = user_names() if is_admin() else {}
    for source in sources:
        name, status, manage = st.columns([5, 2, 2], vertical_alignment="center")
        name.markdown(
            f"**{plain(source_label(source))}**  \n"
            f":gray[:small[{plain(_about(source, owners))}]]"
        )
        status.write(STATUS.get(source["status"], source["status"]))
        if _manages(source):
            manage.button(
                "Manage",
                key=f"manage-{source['id']}",
                width="stretch",
                on_click=_show,
                args=(source["id"],),
            )


def _about(source: dict, owners: dict[int, str]) -> str:
    """What it is and who can use it, in a few words."""
    kind = UPLOADS.get(source["kind"], "Database")
    if not is_admin():
        return f"{kind} · only you and admins" if _manages(source) else kind
    access = "all users" if source.get("open_to_all") else "selected users"
    owner = owners.get(source.get("owner_id"))
    return f"{kind} · {access}" + (f" · added by {owner}" if owner else "")


def _manage_own(source: dict) -> None:
    if source.get("status_detail"):
        st.error(source["status_detail"])
    elif source["status"] == "new":
        st.info(
            "Datalyst is reading your files. They are ready to ask about in a minute."
        )
    upload_panel(source)
    with st.popover("Delete this upload"):
        st.write(
            f"Delete **{source['name']}** and its files? You can no longer ask "
            "about them."
        )
        if st.button(
            "Delete", type="primary", key=f"delete-mine-{source['id']}"
        ) and succeeded(lambda: client().delete_source(source["id"]), "Deleted"):
            _show(None)
            st.rerun()


def _manage(source: dict) -> None:
    status = call(lambda: client().source_status(source["id"])) or {}
    info = status.get("source", source)
    if info.get("status_detail"):
        st.error(info["status_detail"])
    if status and not status.get("workers"):
        st.warning(
            "The background worker is not running, so new tables and schema "
            "changes are not picked up."
        )

    sync, remove, _ = st.columns([1, 1, 2])
    if sync.button("Sync now", width="stretch"):
        call(lambda: client().sync_source(source["id"]), "Sync started")
    with remove.popover("Delete", width="stretch"):
        st.write(
            f"Delete **{source['name']}** and everything Datalyst learned about it?"
        )
        if st.button(
            "Delete source", type="primary", key=f"delete-{source['id']}"
        ) and succeeded(lambda: client().delete_source(source["id"]), "Deleted"):
            _show(None)
            st.rerun()
    st.caption(f"Last checked: {_time(info.get('last_checked_at'))} (UTC)")

    if source["kind"] in UPLOADS:
        upload_panel(source)
    _access(source)

    if source["kind"] not in UPLOADS:
        _edit_connection(source)

    with st.expander("Privacy"), st.form(f"edit-{source['id']}"):
        policy = st.radio(
            "What may be sent to the AI model to describe tables",
            list(POLICIES),
            index=list(POLICIES).index(source["llm_data_policy"]),
            format_func=POLICIES.get,
        )
        if st.form_submit_button("Save") and call(
            lambda: client().update_source(source["id"], llm_data_policy=policy),
            "Saved",
        ):
            st.rerun()


def _edit_connection(source: dict) -> None:
    # Keyed, so it stays open while the form reruns on each choice.
    with st.expander("Connection", key=f"conn-open-{source['id']}"):
        current = call(lambda: client().source_connection(source["id"]))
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
                lambda: client().update_source(source["id"], connection=connection),
                "Connection saved",
            ):
                st.rerun()


def _show_test(connection: dict, problems: list[str], source_id: int | None) -> None:
    if problems:
        st.error(" ".join(problems))
        return
    result = call(lambda: client().test_connection(connection, source_id))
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
    else:
        database_panel(source)


def database_panel(source: dict) -> None:
    saved = call(lambda: client().source_database(source["id"]))
    st.subheader("Database file")
    if saved:
        st.caption(
            f"{saved['size_bytes'] / 1024:,.0f} KB, uploaded "
            f"{_time(saved['updated_at'])} UTC. This is a copy: upload the file "
            "again to bring in newer data. Close the program that uses it first, "
            "or its latest changes may be missing."
        )
    with st.form(f"replace-db-{source['id']}", clear_on_submit=True):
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
            lambda: client().replace_database(
                source["id"], upload.name, upload.getvalue()
            ),
            "Database replaced; changed tables appear within a minute",
        ):
            st.rerun()


def files_panel(source: dict) -> None:
    files = call(lambda: client().source_files(source["id"])) or []
    st.subheader("Files")
    st.caption(
        "Each CSV or Parquet file, and each sheet of an Excel workbook with several sheets, "
        "is a table. Uploading a file with the same name replaces that table."
    )
    if files:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Table": f["table"],
                        "Size": f"{f['size_bytes'] / 1024:,.0f} KB",
                        "Updated (UTC)": _time(f["updated_at"]),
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
                lambda: client().delete_source_file(source["id"], table), "Removed"
            ):
                st.rerun()
    with st.form(f"add-file-{source['id']}", clear_on_submit=True):
        upload = st.file_uploader(
            "Add a file", type=FILE_TYPES, max_upload_size=upload_limit_mb()
        )
        # Only on the click: the file is still there when the page is drawn again.
        if not st.form_submit_button("Upload"):
            return
        if upload is None:
            st.error("Choose a file first.")
        elif call(
            lambda: client().add_source_file(
                source["id"], upload.name, upload.getvalue()
            ),
            "File added; it appears within a minute",
        ):
            st.rerun()


def _access(source: dict) -> None:
    access = call(lambda: client().source_access(source["id"]))
    users = [u for u in call(client().users) or [] if u["role"] != "admin"]
    if access is None:
        return
    st.subheader("Who can use it")
    with st.form(f"access-{source['id']}"):
        everyone = st.radio(
            "Access",
            [True, False],
            index=0 if access["open_to_all"] else 1,
            format_func=lambda open_: "All users" if open_ else "Only selected users",
            horizontal=True,
            label_visibility="collapsed",
        )
        by_label = {f"{u['name'] or u['email']} ({u['email']})": u["id"] for u in users}
        chosen = st.multiselect(
            "Selected users",
            list(by_label),
            default=[k for k, v in by_label.items() if v in access["user_ids"]],
            help="Used only when access is limited. Admins can always use every source.",
        )
        if st.form_submit_button("Save access"):
            saved = call(
                lambda: client().set_source_access(
                    source["id"], everyone, [by_label[k] for k in chosen]
                ),
                "Access saved",
            )
            if saved:
                st.rerun()


def _add_source() -> None:
    if not is_admin():
        upload_form()
        return
    database, upload = st.tabs(["Database", "Upload a file"])
    with database:
        _add_database()
    with upload:
        upload_form()


def upload_form() -> None:
    form = form_key("upload-source")
    with st.form(form):
        st.caption(
            "Upload a CSV, Excel, Parquet or SQLite file to ask questions about it. "
            "You can add more files to the source afterwards, except to a SQLite "
            "database, which is a source of its own."
        )
        name = st.text_input("Name", placeholder="Sales 2024", key=f"{form}-name")
        file = st.file_uploader(
            "CSV, Excel, Parquet or SQLite file",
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
            created = call(
                lambda: client().upload_source(
                    name.strip(), file.name, file.getvalue(), policy
                ),
            )
            if created:
                _added(created)
                clear_form("upload-source")
                st.rerun()


def _added(source: dict) -> None:
    # The name can differ from what was typed: "Sales 2024" is kept as "sales-2024".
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
            lambda: client().create_source(
                name=name.strip(), connection=connection, llm_data_policy=policy
            ),
        )
        if created:
            _added(created)
            clear_form("add")  # the password too
            st.rerun()


def _time(value: str | None) -> str:
    if not value:
        return "never"
    return pd.to_datetime(value).tz_convert(None).strftime("%Y-%m-%d %H:%M")
