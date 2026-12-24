"""What Datalyst knows about a data source: its tables and columns, how they are
linked, and the business terms. Admins can correct all of it here."""

from typing import Any

import pandas as pd
import streamlit as st

from ui.design import (
    ago,
    back,
    count,
    nothing_yet,
    page_title,
    plain,
    row,
    rows,
    section,
)
from ui.session import (
    call,
    clear_form,
    client,
    form_key,
    is_admin,
    needed,
    source_label,
    succeeded,
)

SHOWN = 50
SURE = 0.8  # a link found with less certainty than this is not used
KINDS = {"view": "View", "materialized_view": "View"}
ORIGINS = {
    "declared": "set in the database",
    "inferred": "found by Datalyst",
    "human": "added by an admin",
}
WHOLE_TABLE = ""


def render() -> None:
    sources = needed(client().sources.all)
    opened = st.session_state.get("table_view")
    source = next((s for s in sources if opened and s["id"] == opened[0]), None)
    if source is not None:
        back("All tables", _open, None)
        _table(source, opened[1])
        return
    page_title(
        "Tables",
        "What Datalyst knows about your data. It uses this to answer questions."
        + (" Correct anything that is wrong." if is_admin() else ""),
    )
    if not sources:
        nothing_yet("No data yet. Add some under Data.")
        return
    source = _pick_source(sources)
    tables, links, terms = st.tabs(["Tables", "Links", "Business terms"])
    with tables:
        _tables(source)
    with links:
        _links(source)
    with terms:
        _terms(source)


def _pick_source(sources: list[dict]) -> dict:
    """The one looked at last, or else the one asked about: Streamlit forgets the
    box while a table is open."""
    by_name = {s["name"]: s for s in sources}
    for last in ("tables_source", "active_source"):
        if st.session_state.get(last) in by_name:
            st.session_state.setdefault("tables-source", st.session_state[last])
    if st.session_state.get("tables-source") not in by_name:
        st.session_state["tables-source"] = sources[0]["name"]
    chosen = st.selectbox(
        "Data source",
        list(by_name),
        key="tables-source",
        format_func=lambda name: source_label(by_name[name]),
        label_visibility="collapsed",
        width=260,
    )
    st.session_state.tables_source = chosen
    return by_name[chosen]


def _open(source_id: int | None, table: str = "") -> None:
    st.session_state.table_view = (source_id, table) if source_id else None


# Tables ----------------------------------------------------------------------


def _name(table: dict) -> str:
    return f"{table['schema_name']}.{table['name']}"


def _about(table: dict) -> str:
    parts = [count(len(table["columns"]), "column")]
    if table["kind"] in KINDS:
        parts.insert(0, KINDS[table["kind"]])
    if table.get("row_estimate") is not None:
        parts.append(f"about {count(table['row_estimate'], 'row')}")
    return " · ".join(parts)


def _tables(source: dict) -> None:
    tables = needed(lambda: client().catalog.tables(source["id"]))
    if not tables:
        nothing_yet("No tables yet. Datalyst may still be reading this source.")
        return
    typed = st.text_input(
        "Search",
        placeholder="Search tables and columns",
        label_visibility="collapsed",
        key=f"tables-search-{source['id']}",
    )
    found = [t for t in tables if _mentions(t, typed.strip().lower())]
    st.caption(
        count(len(found), "table")
        + (f". The first {SHOWN} are shown: search to find others." * _many(found))
    )
    with rows("tables"):
        for table in found[:SHOWN]:
            name = _name(table)
            about = " · ".join(filter(None, [_about(table), table.get("description")]))
            with row(f"table-{name}", name, about):
                st.button(
                    "Open",
                    key=f"open-table-{name}",
                    on_click=_open,
                    args=(source["id"], name),
                )


def _many(found: list) -> bool:
    return len(found) > SHOWN


def _mentions(table: dict, text: str) -> bool:
    words = [_name(table), table.get("description") or ""]
    for column in table["columns"]:
        words += [column["name"], column.get("description") or ""]
    return any(text in word.lower() for word in words)


def _table(source: dict, name: str) -> None:
    table = needed(lambda: client().catalog.table(source["id"], name))
    page_title(plain(name), _about(table))
    st.text(_description(table) or "No description yet.")
    if table.get("synced_at"):
        st.caption(f"Structure read {ago(table['synced_at'])}")
    section("Columns")
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Column": c["name"],
                    "Type": c["data_type"],
                    "Key": "Primary key" if c["is_primary_key"] else "",
                    "Description": _description(c) or "",
                    "Examples": ", ".join(map(str, c.get("sample_values") or [])),
                }
                for c in table["columns"]
            ]
        ),
        width="stretch",
        hide_index=True,
    )
    links = [
        link
        for link in needed(lambda: client().catalog.relationships(source["id"]))
        if _in_use(link)
        and any(link[side].startswith(f"{name}.") for side in ("child", "parent"))
    ]
    if links:
        section("Linked to")
        for link in links:
            st.text(f"{link['child']} → {link['parent']}")
    if is_admin():
        _edit_descriptions(source, name, table)


def _description(thing: dict) -> str | None:
    """As the AI model gets it: a person's own words, then the database's, then AI's."""
    if thing.get("description_origin") == "human":
        return thing["description"]
    return thing.get("comment") or thing.get("description")


def _edit_descriptions(source: dict, name: str, table: dict) -> None:
    section(
        "Edit a description",
        "What you write is kept, and used instead of the automatic one.",
    )
    things = {WHOLE_TABLE: table, **{c["name"]: c for c in table["columns"]}}
    chosen = st.selectbox(
        "Describe",
        list(things),
        format_func=lambda c: c or "The table itself",
        key=f"describe-{name}",
    )
    thing = things[chosen]
    own = thing.get("description_origin") == "human"
    form = form_key(f"description-{name}-{chosen}")
    with st.form(form, border=False):
        text = st.text_area(
            "Description",
            value=_description(thing) or "",
            max_chars=2000,
            key=f"{form}-text",
        )
        with st.container(horizontal=True):
            save = st.form_submit_button("Save", type="primary")
            automatic = own and st.form_submit_button(
                "Use the automatic one", type="tertiary"
            )
    if save and not text.strip():
        st.error("Write a description first.")
        return
    if save or automatic:
        new = text.strip() if save else None
        if succeeded(
            lambda: client().catalog.describe(source["id"], name, chosen or None, new),
            "Saved" if save else "The automatic description is used again",
        ):
            clear_form(f"description-{name}-{chosen}")
            st.rerun()


# Links -----------------------------------------------------------------------


def _in_use(link: dict) -> bool:
    return link["status"] == "active" and link["confidence"] >= SURE


def _links(source: dict) -> None:
    st.caption("How tables belong together. Datalyst uses these to combine them.")
    if is_admin() and st.button("Add link", icon=":material/add:"):
        _add_link(source)
    links = needed(lambda: client().catalog.relationships(source["id"]))
    if not links:
        nothing_yet("No links yet.")
        return
    with rows("links"):
        for link in links:
            _link(source, link)


def _link(source: dict, link: dict) -> None:
    used = _in_use(link)
    about = ORIGINS.get(link["origin"], link["origin"])
    if link["origin"] == "inferred":
        about += f", {link['confidence']:.0%} sure"
    state = "used" if used else "not used"
    with row(f"link-{link['id']}", f"{link['child']} → {link['parent']}", about, state):
        if not is_admin():
            return
        if used:
            clicked = st.button("Reject", key=f"reject-{link['id']}")
        else:
            clicked = st.button("Accept", key=f"accept-{link['id']}")
        if clicked and succeeded(lambda: _decide(source, link, not used)):
            st.rerun()


def _decide(source: dict, link: dict, use: bool) -> None:
    if use and link["confidence"] < SURE:
        # Datalyst itself is not sure enough to use it: now an admin says so.
        client().catalog.add_relationship(source["id"], link["child"], link["parent"])
    else:
        status = "active" if use else "rejected"
        client().catalog.set_relationship(source["id"], link["id"], status)


@st.dialog("Add link")
def _add_link(source: dict) -> None:
    st.caption(
        "For example, orders.customer_id belongs to customers.id. Datalyst then "
        "knows how to combine the two tables."
    )
    tables = {
        _name(t): t for t in needed(lambda: client().catalog.tables(source["id"]))
    }
    child = _pick_column("Table", "Column", tables, "child")
    parent = _pick_column("Belongs to table", "Column there", tables, "parent")
    if st.button("Add", type="primary", key="add-link"):
        if not child or not parent:
            st.error("Choose both columns.")
        elif call(
            lambda: client().catalog.add_relationship(source["id"], child, parent),
            "Link added",
        ):
            st.rerun()


def _pick_column(
    table_label: str, column_label: str, tables: dict[str, dict], key: str
) -> str | None:
    left, right = st.columns(2)
    table = left.selectbox(
        table_label, list(tables), index=None, key=f"link-{key}-table"
    )
    columns = [c["name"] for c in tables[table]["columns"]] if table else []
    column = right.selectbox(
        column_label, columns, index=None, key=f"link-{key}-column-{table}"
    )
    return f"{table}.{column}" if table and column else None


# Business terms --------------------------------------------------------------


def _terms(source: dict) -> None:
    st.caption("Words your company uses, and what they mean in this data.")
    if is_admin() and st.button("Add term", icon=":material/add:"):
        _edit_term(source, None)
    terms = needed(lambda: client().catalog.terms(source["id"]))
    if not terms:
        nothing_yet("No business terms yet.")
        return
    with rows("terms"):
        for term in terms:
            _term(source, term)


def _term(source: dict, term: dict) -> None:
    with row(f"term-{term['id']}", term["term"], term["definition"]):
        if is_admin():
            if st.button("Edit", key=f"edit-term-{term['id']}"):
                _edit_term(source, term)
            if st.button("Delete", key=f"delete-term-{term['id']}") and succeeded(
                lambda: client().catalog.delete_term(source["id"], term["term"]),
                "Deleted",
            ):
                st.rerun()
    if term.get("sql_hint"):
        st.code(term["sql_hint"], language="sql", wrap_lines=True)


@st.dialog("Business term")
def _edit_term(source: dict, term: dict | None) -> None:
    old: dict[str, Any] = term or {}
    name = f"term-{source['id']}-{old.get('id', 'new')}"
    form = form_key(name)
    with st.form(form, border=False):
        word = st.text_input(
            "Term",
            value=old.get("term", ""),
            placeholder="Net revenue",
            max_chars=200,
            disabled=term is not None,
            key=f"{form}-term",
        )
        definition = st.text_area(
            "Meaning",
            value=old.get("definition", ""),
            placeholder="Total of paid orders, without tax",
            max_chars=2000,
            key=f"{form}-definition",
        )
        hint = st.text_area(
            "Query that works it out (optional)",
            value=old.get("sql_hint") or "",
            placeholder="SELECT sum(amount) FROM orders WHERE status = 'paid'",
            max_chars=2000,
            key=f"{form}-hint",
        )
        if st.form_submit_button("Save", type="primary"):
            word = old.get("term") or word.strip()
            if not word or not definition.strip():
                st.error("Enter the term and what it means.")
            elif call(
                lambda: client().catalog.save_term(
                    source["id"], word, definition.strip(), hint.strip() or None
                ),
                "Saved",
            ):
                clear_form(name)
                st.rerun()
