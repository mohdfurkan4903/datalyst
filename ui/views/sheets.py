"""Google Sheets as a data source: the form to add some, and what they are now."""

from collections.abc import Callable

import pandas as pd
import streamlit as st

from ui.design import ago, section, written
from ui.session import call, clear_form, client, form_key, needed

KIND = "google-sheets"
LINK, PRIVATE = "Anyone with the link", "Private"
SHARING = {
    LINK: 'In Google Sheets: **Share → General access → "Anyone with the link"**, as '
    "Viewer. Anyone who gets the link can then see the sheet.",
    PRIVATE: "Datalyst reads it as a Google service account, which only sees what is "
    "shared with it:\n"
    "1. In the [Google Cloud console](https://console.cloud.google.com/), turn on the "
    "**Google Drive API**, and make a **service account** with a **JSON key**.\n"
    "2. In Google Sheets, choose **Share** and add the service account's e-mail "
    "address as **Viewer**.\n"
    "3. Upload the key here.",
}
LINKS_HELP = "Copy it from the browser's address bar. One link per line for several."


def add_form(policies: dict[str, str], added: Callable[[dict], None]) -> None:
    st.caption(
        "Ask questions about a Google Sheet. Datalyst keeps a copy and fetches the "
        "sheet again every 15 minutes. It never changes the sheet."
    )
    form = form_key("sheets")
    name = st.text_input("Name", placeholder="Budget", key=f"{form}-name")
    links = _links("", form)
    sharing = st.radio(
        "Who can open the sheet",
        list(SHARING),
        horizontal=True,
        key=f"{form}-sharing",
    )
    st.markdown(SHARING[sharing])
    key = _key_file(form) if sharing == PRIVATE else None
    policy = st.radio(
        "What may be sent to the AI model to describe tables",
        list(policies),
        format_func=policies.get,
        key=f"{form}-policy",
    )
    if not st.button("Connect", type="primary", key=f"{form}-connect"):
        return
    if not name.strip() or not links:
        st.error("Give the source a name and paste the link to a sheet.")
        return
    if sharing == PRIVATE and not key:
        st.error("Choose the key file of the service account.")
        return
    with st.spinner("Fetching the sheet…"):
        created = call(lambda: client().create_sheets(name.strip(), links, key, policy))
    if created:
        added(created)
        clear_form("sheets")
        st.rerun()


def panel(source: dict) -> None:
    about = needed(lambda: client().source_sheets(source["id"]))
    section("Google Sheets", "Fetched every 15 minutes. Each tab with data is a table.")
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Sheet": s["title"],
                    "Tables": ", ".join(s["tables"]),
                    "Fetched": ago(s["fetched_at"]),
                    "Link": s["link"],
                }
                for s in about["sheets"]
            ]
        ),
        width="stretch",
        hide_index=True,
        column_config={"Link": st.column_config.LinkColumn(display_text="Open")},
    )
    if about["service_account"]:
        st.caption(f"Read as {written(about['service_account'])}")
    if st.button("Fetch now", icon=":material/sync:", key=f"fetch-{source['id']}"):
        with st.spinner("Fetching…"):
            fetched = call(lambda: client().refresh_sheets(source["id"]), "Fetched")
        if fetched:
            st.rerun()
    _change(source, about)


def _change(source: dict, about: dict) -> None:
    with st.expander("Change the sheets or the key", key=f"sheets-{source['id']}"):
        form = form_key(f"sheets-{source['id']}")
        links = _links("\n".join(s["link"] for s in about["sheets"]), form)
        private = bool(about["service_account"])
        sharing = st.radio(
            "Who can open them",
            list(SHARING),
            index=1 if private else 0,
            horizontal=True,
            key=f"{form}-sharing",
        )
        st.markdown(SHARING[sharing])
        key: str | None = ""  # removes the stored one
        if sharing == PRIVATE:
            # None keeps the stored one.
            key = _key_file(form, "New key (JSON). Empty keeps the one now used")
        if not st.button("Save", type="primary", key=f"{form}-save"):
            return
        if not links:
            st.error("Keep at least one link, or delete the source.")
        elif sharing == PRIVATE and not private and not key:
            st.error("Choose the key file of the service account.")
        else:
            with st.spinner("Fetching…"):
                saved = call(
                    lambda: client().change_sheets(source["id"], links, key), "Saved"
                )
            if saved:
                clear_form(f"sheets-{source['id']}")
                st.rerun()


def _links(value: str, form: str) -> list[str]:
    text = st.text_area(
        "Links to the sheets",
        value,
        placeholder="https://docs.google.com/spreadsheets/d/…",
        help=LINKS_HELP,
        height=80,
        key=f"{form}-links",
    )
    return [line.strip() for line in text.splitlines() if line.strip()]


def _key_file(
    form: str, label: str = "Key of the service account (JSON)"
) -> str | None:
    file = st.file_uploader(label, type="json", max_upload_size=1, key=f"{form}-key")
    return file.getvalue().decode("utf-8", "replace") if file else None
