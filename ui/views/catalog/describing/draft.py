"""What an admin said about a source and what became of it, kept in the session until
it is saved: nobody wants to say it twice. A draft has:

- ``words``: what was said and typed so far
- ``version``: goes up when the box has to start from other ``words``
- ``recordings``: how many were heard, to give the next one an empty recorder
- ``failed``: the recording that could not be turned into text, if any
- ``suggested``: what to check, or None before that
"""

import streamlit as st

OPENED = "describing"
DRAFTS = "describing_drafts"


def described_source() -> int | None:
    """The id of the source that is being described now."""
    return st.session_state.get(OPENED)


def start_describing(source: dict) -> None:
    st.session_state[OPENED] = source["id"]
    st.session_state.tables_source = source["name"]  # the page to come back to


def stop_describing() -> None:
    st.session_state[OPENED] = None


def draft_of(source_id: int) -> dict:
    drafts = st.session_state.setdefault(DRAFTS, {})
    empty = {
        "words": "",
        "version": 0,
        "recordings": 0,
        "failed": None,
        "suggested": None,
    }
    return drafts.setdefault(source_id, empty)


def forget_draft(source_id: int) -> None:
    """The next one gets new widgets, or the browser would fill in the old words."""
    done = draft_of(source_id)
    st.session_state[DRAFTS].pop(source_id)
    draft_of(source_id).update(
        version=done["version"] + 1, recordings=done["recordings"] + 1
    )


def add_words(draft: dict, words: str) -> None:
    draft["words"] = f"{draft['words'].rstrip()}\n{words}".lstrip()
    draft["version"] += 1
