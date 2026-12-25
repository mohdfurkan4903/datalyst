from typing import Any

import pandas as pd
import streamlit as st


def pick_row(frame: pd.DataFrame, items: list, key: str, **options) -> Any:
    """A table to pick one row from; returns that row's item, or None.

    Streamlit remembers the picked row by its position, which means another item,
    or none, once the rows change. So the item itself is remembered, at the moment
    of the click, from the rows that were on screen. ``key`` must differ for each
    set of filters: other rows are another table, with nothing picked yet. It is the
    name of the table, a colon and the filters."""
    items_on_screen = st.session_state.setdefault("drawn_rows", {})
    picked_items = st.session_state.setdefault("picked_rows", {})

    def remember_picked() -> None:
        positions = st.session_state[key].selection.rows
        items_clicked_on = items_on_screen.get(key, [])
        if positions and positions[0] < len(items_clicked_on):
            picked_items[key] = items_clicked_on[positions[0]]
        else:
            picked_items[key] = None

    event = st.dataframe(
        frame,
        width="stretch",
        hide_index=True,
        key=key,
        on_select=remember_picked,
        selection_mode="single-row",
        **options,
    )
    for other_key in _keys_with_other_filters(key, items_on_screen):
        items_on_screen.pop(other_key)
        picked_items.pop(other_key, None)
    items_on_screen[key] = items
    return picked_items.get(key) if event.selection.rows else None


def _keys_with_other_filters(key: str, keys: dict[str, list]) -> list[str]:
    table_name = _table_name(key)
    return [
        other for other in keys if _table_name(other) == table_name and other != key
    ]


def _table_name(key: str) -> str:
    return key.split(":", 1)[0]
