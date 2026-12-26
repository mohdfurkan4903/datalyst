from collections.abc import Iterator

import streamlit as st

from ui.design import count, plain, section, written
from ui.session import client, succeeded
from ui.views.catalog.describing.draft import forget_draft, stop_describing
from ui.views.catalog.link_rules import link_title

KINDS = ("descriptions", "terms", "links")
MOST_CHARACTERS = 2000


def count_suggested(suggested: dict) -> int:
    return sum(len(suggested[kind]) for kind in KINDS)


def check_suggestions(source_id: int, draft: dict) -> None:
    suggested = draft["suggested"]
    show_not_placed(suggested)
    about_source = [d for d in suggested["descriptions"] if d["table"] is None]
    about_tables = [d for d in suggested["descriptions"] if d["table"] is not None]
    key = f"describing-{source_id}-{draft['version']}"
    for title, items, show in (
        ("The data source", about_source, _show_description),
        ("Tables and columns", about_tables, _show_description),
        ("Business terms", suggested["terms"], _show_term),
        ("Links", suggested["links"], _show_link),
    ):
        if items:
            section(title)
        for number, item in enumerate(items):
            with st.container(border=True):
                show(item, f"{key}-{title}-{number}")
    _buttons(source_id, draft)


def show_not_placed(suggested: dict) -> None:
    if suggested["not_placed"]:
        listed = "\n".join(f"- {plain(each)}" for each in suggested["not_placed"])
        st.warning(
            "This doesn't seem to belong to any table or column here, so it won't be "
            f"saved:\n{listed}"
        )


def _show_description(item: dict, key: str) -> None:
    if item["table"] is None:
        label = "The source as a whole"
    elif item["column"] is None:
        label = f"**{plain(item['table'])}**"
    else:
        label = f"**{plain(item['table'])}** · {plain(item['column'])}"
    if _wanted(item, label, key):
        _edit(item, "text", "Description", key)
        _show_current(item)


def _show_term(item: dict, key: str) -> None:
    if not _wanted(item, f"**{plain(item['term'])}**", key):
        return
    if item["current"] is None:
        name_key = f"{key}-term"
        st.session_state.setdefault(name_key, item["term"])
        typed = st.text_input("Term", max_chars=200, key=name_key)
        item["typed_term"] = typed.strip()
    _edit(item, "definition", "Meaning", key)
    _show_current(item)
    if item["sql_hint"]:
        st.caption("The query it has stays as it is:")
        st.code(item["sql_hint"], language="sql", wrap_lines=True)


def _show_link(item: dict, key: str) -> None:
    _wanted(item, plain(link_title(item)), key)


def _wanted(item: dict, label: str, key: str) -> bool:
    # Kept in the item too: Streamlit forgets what was on a page that is left.
    st.session_state.setdefault(f"{key}-wanted", item.get("wanted", True))
    item["wanted"] = st.checkbox(label, key=f"{key}-wanted")
    return item["wanted"]


def _edit(item: dict, field: str, label: str, key: str) -> None:
    st.session_state.setdefault(f"{key}-text", item[field])
    item[field] = st.text_area(
        label,
        max_chars=MOST_CHARACTERS,
        height="content",
        label_visibility="collapsed",
        key=f"{key}-text",
    )


def _show_current(item: dict) -> None:
    if item["current"]:
        st.caption(f"Now: {written(item['current'])}")


def _buttons(source_id: int, draft: dict) -> None:
    checked = {
        kind: [item for item in draft["suggested"][kind] if item["wanted"]]
        for kind in KINDS
    }
    number = count_suggested(checked)
    with st.container(horizontal=True):
        is_saved = st.button(
            f"Save {count(number, 'entry', 'entries')}" if number else "Save",
            type="primary",
            disabled=not number,
        )
        if st.button("Change my words"):
            draft["suggested"] = None
            draft["version"] += 1
            st.rerun()
    if is_saved:
        _save(source_id, checked)


def _save(source_id: int, checked: dict) -> None:
    if problem := next(_problems(checked), None):
        st.error(problem)
        return
    descriptions = [
        {name: item[name] for name in ("table", "column", "text")}
        for item in checked["descriptions"]
    ]
    terms = [
        {"term": _term_name(item), "definition": item["definition"]}
        for item in checked["terms"]
    ]
    links = [
        {end: item[end] for end in ("child", "parent")} for item in checked["links"]
    ]
    if succeeded(
        lambda: client().catalog.save_suggestions(
            source_id, descriptions, terms, links
        ),
        "Saved. Datalyst uses it from the next question on.",
    ):
        forget_draft(source_id)
        stop_describing()
        st.rerun()


def _problems(checked: dict) -> Iterator[str]:
    texts = [item["text"] for item in checked["descriptions"]]
    texts += [item["definition"] for item in checked["terms"]]
    if not all(text.strip() for text in texts):
        yield "One of the texts is empty. Write something, or untick it."
    names = [_term_name(item) for item in checked["terms"]]
    if not all(any(letter.isalnum() for letter in name) for name in names):
        yield "A term needs a letter or a number."
    if len({name.lower() for name in names}) < len(names):
        yield "Two of the terms have the same name."


def _term_name(item: dict) -> str:
    return item.get("typed_term", item["term"])
