import streamlit as st

LINK, PRIVATE = "Anyone with the link", "Private"
HOW_TO_SHARE = {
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


def links_field(form: str, saved_links: list[str]) -> list[str]:
    text = st.text_area(
        "Links to the sheets",
        "\n".join(saved_links),
        placeholder="https://docs.google.com/spreadsheets/d/…",
        help="Copy it from the browser's address bar. One link per line for several.",
        height=80,
        key=f"{form}-links",
    )
    return [line.strip() for line in text.splitlines() if line.strip()]


def is_private_choice(form: str, question: str, is_private: bool = False) -> bool:
    """Whether the sheets are private; explains how to share them either way."""
    sharing = st.radio(
        question,
        [LINK, PRIVATE],
        index=1 if is_private else 0,
        horizontal=True,
        key=f"{form}-sharing",
    )
    st.markdown(HOW_TO_SHARE[sharing])
    return sharing == PRIVATE


def key_file_field(form: str, label: str) -> str | None:
    """The text of the service account's key, once a file is chosen."""
    file = st.file_uploader(label, type="json", max_upload_size=1, key=f"{form}-key")
    return file.getvalue().decode("utf-8", "replace") if file else None
