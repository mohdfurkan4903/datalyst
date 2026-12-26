"""What every page is made of, so that all of them look and read the same."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo

import streamlit as st

LOGO = str(Path(__file__).parent / "assets" / "logo.svg")

MARKDOWN_CHARACTERS = "\\`*_{}[]()#+-.!|~<>$:"

# A state is always a word with a color, never a color alone.
STATES = {
    "ready": ("Ready", "green"),
    "new": ("Reading", "blue"),
    "syncing": ("Updating", "blue"),
    "active": ("Active", "green"),
    "blocked": ("Blocked", "red"),
    "expired": ("Expired", "red"),
    "ok": ("OK", "green"),
    "success": ("Answered", "green"),
    "declined": ("Declined", "orange"),
    "noted": ("Noted", "gray"),
    "used": ("Used", "green"),
    "not used": ("Not used", "gray"),
    "error": ("Failed", "red"),
}


def plain(text: str) -> str:
    """Text for a label, where Markdown would be drawn: shown as it was typed."""
    return "".join(
        f"\\{character}" if character in MARKDOWN_CHARACTERS else character
        for character in text
    )


def written(text: str) -> str:
    """The same for whole messages: their line breaks stay too."""
    return "  \n".join(plain(line) for line in text.splitlines())


def page_title(
    title: str,
    about: str | None = None,
    action: str | None = None,
    on_action: Callable[[], None] | None = None,
) -> bool:
    """The top of a page: its name, what it is for, and its one main action.

    True when the action was clicked and has no ``on_action`` of its own."""
    clicked = False
    with st.container(
        key="page-title",
        horizontal=True,
        horizontal_alignment="distribute",
        vertical_alignment="center",
    ):
        st.title(title, anchor=False, width="content")
        if action:
            clicked = st.button(
                action, icon=":material/add:", type="primary", on_click=on_action
            )
    if about:
        st.caption(about)
    return clicked and on_action is None


def section(title: str, about: str | None = None) -> None:
    st.subheader(title, anchor=False)
    if about:
        st.caption(about)


def back(label: str, on_click: Callable[..., None], *args) -> None:
    st.button(
        label,
        icon=":material/arrow_back:",
        type="tertiary",
        on_click=on_click,
        args=args,
    )


@contextmanager
def rows(name: str) -> Iterator[None]:
    """A list with a thin line between its rows."""
    with st.container(key=f"rows-{name}", gap=None):
        yield


@contextmanager
def row(key: str, title: str, about: str = "", state: str | None = None) -> Iterator:
    """One thing in a list: its name, a line about it, its state, and, drawn by
    the caller, what can be done with it."""
    with st.container(
        key=f"row-{key}",
        horizontal=True,
        horizontal_alignment="distribute",
        vertical_alignment="center",
    ):
        with st.container(gap=None, width="stretch"):
            st.markdown(f"**{plain(title)}**")
            if about:
                st.caption(plain(about))
        if state:
            badge(state)
        yield


def badge(state: str) -> None:
    label, color = STATES.get(state, (state.capitalize(), "gray"))
    st.badge(label, color=color)


def state_name(state: str) -> str:
    return STATES.get(state, (state.capitalize(), ""))[0]


def asks_first(label: str, question: str, key: str) -> bool:
    """A button for what can't be undone: True when it was pressed again below the
    question."""
    with st.popover(label, key=f"ask-{key}"):
        st.write(question)
        return st.button(label, type="primary", key=key)


def nothing_yet(text: str) -> None:
    """A list with nothing in it: says what would be there and how to start."""
    with st.container(border=True, horizontal_alignment="center"):
        st.caption(text, text_alignment="center")


def count(number: int, one: str, many: str | None = None) -> str:
    """``count(1, "row")`` is "1 row", ``count(1200, "row")`` "1,200 rows"."""
    word = one if number == 1 else many or f"{one}s"
    return f"{number:,} {word}"


def file_size(size: int) -> str:
    if size < 1024 * 1024:
        return f"{max(size / 1024, 1):,.0f} KB"
    return f"{size / 1024 / 1024:,.1f} MB"


def timezone() -> tzinfo:
    """The browser's time zone: times are shown as on the user's own clock."""
    try:
        return ZoneInfo(st.context.timezone or "UTC")
    except (KeyError, ValueError, OSError):  # not a name this server knows
        return UTC


def local_time(value: str | datetime | None) -> datetime | None:
    """A time for a table: on the user's clock, without the zone."""
    if not value:
        return None
    moment = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(timezone()).replace(tzinfo=None)


def ago(value: str | datetime | None, never: str = "never") -> str:
    """How long ago, in words, up to a week; then the date."""
    moment = local_time(value)
    if moment is None:
        return never
    passed = datetime.now(timezone()).replace(tzinfo=None) - moment
    if passed < timedelta(minutes=1):
        return "just now"
    if passed < timedelta(hours=1):
        return count(int(passed.total_seconds() // 60), "minute") + " ago"
    if passed < timedelta(days=1):
        return count(int(passed.total_seconds() // 3600), "hour") + " ago"
    if passed < timedelta(days=7):
        return count(passed.days, "day") + " ago"
    return on_date(moment)


def on_date(value: str | datetime) -> str:
    """The day of a time already on the user's clock, or of one from the API."""
    moment = value if isinstance(value, datetime) else local_time(value)
    return f"{moment.day} {moment:%b %Y}"
