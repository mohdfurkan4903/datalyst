"""Long lists, newest first, a part at a time."""

from collections.abc import Callable, Hashable
from typing import Any

import streamlit as st

from ui.session import needed


class Pages:
    """The part of a list someone is at. Other ``filters`` start at the newest again."""

    def __init__(self, name: str, filters: Hashable, size: int) -> None:
        self._name, self._size = name, size
        kept = st.session_state.get(f"pages-{name}")
        self._page = kept[1] if kept and kept[0] == filters else 0
        self._filters = filters
        self._has_older = False

    @property
    def is_first(self) -> bool:
        return self._page == 0

    @property
    def key(self) -> str:
        """Differs for each part: other rows are another table."""
        return f"{self._filters}-{self._page}"

    def load(self, ask: Callable[..., list[dict[str, Any]]]) -> list[dict[str, Any]]:
        # One more than is shown tells whether there are older ones.
        found = needed(
            lambda: ask(limit=self._size + 1, offset=self._page * self._size)
        )
        self._has_older = len(found) > self._size
        return found[: self._size]

    def buttons(self) -> None:
        if self.is_first and not self._has_older:
            return
        with st.container(horizontal=True, vertical_alignment="center"):
            if not self.is_first:
                self._button("Newer", self._page - 1)
            if self._has_older:
                self._button("Older", self._page + 1)
            first = self._page * self._size
            st.caption(f"{first + 1:,} to {first + self._size:,}, newest first")

    def _button(self, label: str, page: int) -> None:
        if st.button(label, key=f"{self._name}-{label}"):
            st.session_state[f"pages-{self._name}"] = (self._filters, page)
            st.rerun()
