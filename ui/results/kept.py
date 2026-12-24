import streamlit as st

RESULTS_KEPT = 20


def keep_result(entry_id: int | None, result: dict | None) -> None:
    """Remember what an answer showed, so its chat can be opened again without
    running the query again. Only the latest: results can be large."""
    if entry_id is None or result is None:
        return
    kept = st.session_state.setdefault("kept_results", {})
    kept.pop(entry_id, None)
    kept[entry_id] = result
    while len(kept) > RESULTS_KEPT:
        kept.pop(next(iter(kept)))
