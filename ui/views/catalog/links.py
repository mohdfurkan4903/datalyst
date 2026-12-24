import streamlit as st

from ui.design import nothing_yet, row, rows
from ui.session import client, is_admin, needed, succeeded
from ui.views.catalog.add_link import add_link
from ui.views.catalog.link_rules import is_sure, is_used, link_title

ORIGINS = {
    "declared": "set in the database",
    "inferred": "found by Datalyst",
    "human": "added by an admin",
}


def show_links(source: dict) -> None:
    st.caption("How tables belong together. Datalyst uses these to combine them.")
    if is_admin() and st.button("Add link", icon=":material/add:"):
        add_link(source["id"])
    links = needed(lambda: client().catalog.relationships(source["id"]))
    if not links:
        nothing_yet("No links yet.")
        return
    with rows("links"):
        for link in links:
            _show_row(source["id"], link)


def _show_row(source_id: int, link: dict) -> None:
    state = "used" if is_used(link) else "not used"
    with row(f"link-{link['id']}", link_title(link), _where_from(link), state):
        if not is_admin():
            return
        if is_used(link):
            is_clicked = st.button("Reject", key=f"reject-{link['id']}")
            decide = _reject
        else:
            is_clicked = st.button("Accept", key=f"accept-{link['id']}")
            decide = _accept
        if is_clicked and succeeded(lambda: decide(source_id, link)):
            st.rerun()


def _where_from(link: dict) -> str:
    origin = ORIGINS.get(link["origin"], link["origin"])
    if link["origin"] == "inferred":
        return f"{origin}, {link['confidence']:.0%} sure"
    return origin


def _reject(source_id: int, link: dict) -> None:
    client().catalog.set_relationship(source_id, link["id"], "rejected")


def _accept(source_id: int, link: dict) -> None:
    if is_sure(link):
        client().catalog.set_relationship(source_id, link["id"], "active")
    else:
        # Datalyst itself is not sure enough to use it: now an admin says so.
        client().catalog.add_relationship(source_id, link["child"], link["parent"])
