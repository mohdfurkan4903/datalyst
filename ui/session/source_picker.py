import streamlit as st

from ui.session.cookies import keep_last_source_id, last_source_id
from ui.session.names import source_label
from ui.session.person import current_user

AUTO = ""  # in the picker: Datalyst works out the source. No source has this name.


def pick_source(sources: list[dict], key: str, current: int | None) -> dict | None:
    """Which of ``sources`` (not empty) to ask; None leaves it to Datalyst, which is
    offered when there are several. ``current`` is chosen at first."""
    has_several = len(sources) > 1
    names = [source["name"] for source in sources]
    options = [AUTO, *names] if has_several else names
    # Also after a visit to another page, where Streamlit forgets the widget.
    if st.session_state.get(key) not in options:
        first_choice = _first_choice(sources, current)
        st.session_state[key] = first_choice if first_choice in options else options[0]

    about = "The data to ask about"
    if has_several:
        about += ". Auto finds the right source for you."
    labels = {AUTO: "Auto", **{s["name"]: source_label(s) for s in sources}}
    chosen = st.selectbox(
        "Data source",
        options,
        key=key,
        format_func=labels.get,
        on_change=_remember_picked,
        args=(sources, key),
        label_visibility="collapsed",
        width=260,
        help=about,
    )
    return _find(sources, chosen)


def last_picked(sources: list[dict]) -> str | None:
    """The name of the source this person last picked, also before a refresh."""
    if "active_source" in st.session_state:
        return st.session_state.active_source
    source_id = last_source_id(current_user().get("id"))
    for source in sources:
        if str(source["id"]) == source_id:
            return source["name"]
    return None


def _first_choice(sources: list[dict], current: int | None) -> str | None:
    for source in sources:
        if source["id"] == current:
            return source["name"]
    return last_picked(sources)


def _remember_picked(sources: list[dict], key: str) -> None:
    """Only what the person picked: not the source Datalyst chose for a chat."""
    name = st.session_state[key]
    st.session_state.active_source = name
    picked = _find(sources, name)
    keep_last_source_id(current_user().get("id"), picked["id"] if picked else 0)


def _find(sources: list[dict], name: str) -> dict | None:
    return next((source for source in sources if source["name"] == name), None)
