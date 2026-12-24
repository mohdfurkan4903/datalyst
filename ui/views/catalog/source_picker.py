import streamlit as st

from ui.session import source_label

PICKER = "tables-source"


def pick_source(sources: list[dict]) -> dict:
    by_name = {source["name"]: source for source in sources}
    names = list(by_name)
    if PICKER not in st.session_state:
        st.session_state[PICKER] = _last_used(names) or names[0]
    elif st.session_state[PICKER] not in names:  # deleted, or no longer allowed
        st.session_state[PICKER] = names[0]
    chosen = st.selectbox(
        "Data source",
        names,
        key=PICKER,
        format_func=lambda name: source_label(by_name[name]),
        label_visibility="collapsed",
        width=260,
    )
    st.session_state.tables_source = chosen
    return by_name[chosen]


def _last_used(names: list[str]) -> str | None:
    """The one looked at last, or else the one asked about: Streamlit forgets the
    box while a table is open."""
    for last_used in ("tables_source", "active_source"):
        if st.session_state.get(last_used) in names:
            return st.session_state[last_used]
    return None
