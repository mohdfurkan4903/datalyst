"""The Tables page: what everyone sees, and what only admins can change."""

import httpx
import pytest

from tests.unit.test_ui import SHOP, STOCK, FakeClient, _page, make_client


def _column(name, **more):
    return {
        "name": name,
        "data_type": "text",
        "is_primary_key": name == "id",
        "comment": None,
        "description": None,
        "description_origin": None,
        "sample_values": [],
        **more,
    }


ORDERS = {
    "schema_name": "public",
    "name": "orders",
    "kind": "table",
    "row_estimate": 2000,
    "comment": "One row per checkout",
    "description": None,
    "description_origin": None,
    "columns": [
        _column("id"),
        _column("status", description="Mine", description_origin="human"),
    ],
}
CUSTOMERS = {**ORDERS, "name": "customers", "columns": [_column("id")]}
LINK = {
    "id": 7,
    "child": "public.orders.customer_id",
    "parent": "public.customers.id",
    "origin": "inferred",
    "confidence": 0.9,
    "status": "active",
}
UNSURE = {**LINK, "id": 8, "child": "public.orders.code", "confidence": 0.6}
TERM = {"id": 3, "term": "Net/gross", "definition": "Before tax", "sql_hint": None}


def _fake(**more):
    return FakeClient(
        sources__all=[SHOP],
        catalog__tables=[ORDERS, CUSTOMERS],
        catalog__table=ORDERS,
        catalog__relationships=[LINK, UNSURE],
        catalog__terms=[TERM],
        **more,
    )


def _open_page(fake, admin=True, table=None):
    def body():
        import streamlit as st

        from ui.views.catalog import render

        st.session_state.admin = admin
        if not admin:
            st.session_state.user = {"id": 2, "email": "u@x.io", "role": "analyst"}
        if table and "table_view" not in st.session_state:
            st.session_state.table_view = (1, table)
        render()

    test = _page(fake, body).run()
    assert not test.exception, test.exception
    return test


def _dialog(fake, dialog, *args):
    """The dialog kept open: the test runner closes it on every click."""
    test = _page(fake, lambda: dialog(*args)).run()
    assert not test.exception, test.exception
    return test


def _save(test):
    next(b for b in test.button if b.label == "Save").click().run()
    assert not test.exception, test.exception


def _labels(test):
    return [b.label for b in test.button]


def _click(test, key):
    test.button(key=key).click().run()
    assert not test.exception, test.exception


def _changes(fake):
    reads = {
        "sources__all",
        "catalog__tables",
        "catalog__table",
        "catalog__relationships",
        "catalog__terms",
        "questions__examples",
        "account__me",
    }
    return [(name, args) for name, args, _ in fake.calls if name not in reads]


def test_everyone_sees_the_tables_links_and_terms_but_no_way_to_change_them():
    fake = _fake()
    test = _open_page(fake, admin=False)
    assert _labels(test) == ["Open", "Open"]
    shown = " ".join(m.value for m in [*test.markdown, *test.caption])
    for text in ("public.orders", "public.customers.id", "Before tax"):
        assert text in shown.replace("\\", "")

    _click(test, "open-table-public.orders")
    assert test.title[0].value.replace("\\", "") == "public.orders"
    assert list(test.dataframe[0].value["Column"]) == ["id", "status"]
    assert list(test.dataframe[0].value["Description"]) == ["", "Mine"]
    assert "One row per checkout" in [t.value for t in test.text]
    assert not test.text_area and _labels(test) == ["All tables"]


def test_the_source_stays_chosen_after_a_table_was_open():
    fake = _fake()
    fake.answers["sources__all"] = [SHOP, STOCK]
    test = _open_page(fake)
    box = test.selectbox(key="tables-source")
    assert (list(box.options), box.value) == (["shop", "stock"], "shop")
    box.set_value("stock").run()
    _click(test, "open-table-public.orders")
    assert ("catalog__table", (2, "public.orders"), {}) in fake.calls
    next(b for b in test.button if b.label == "All tables").click().run()
    assert not test.exception, test.exception
    assert test.selectbox(key="tables-source").value == "stock"


def test_tables_are_found_by_a_column():
    test = _open_page(_fake(), admin=False)
    test.text_input[0].set_value("STATUS").run()
    assert [b.key for b in test.button] == ["open-table-public.orders"]


def test_a_source_that_was_not_read_yet_says_so():
    fake = FakeClient(sources__all=[SHOP])
    shown = [c.value for c in _open_page(fake, admin=False).caption]
    assert any("may still be reading" in text for text in shown)
    assert "No links yet." in shown and "No business terms yet." in shown


def test_an_admin_describes_the_table_and_its_columns():
    fake = _fake(describe=None)
    test = _open_page(fake, table="public.orders")
    test.text_area[0].set_value("  Every checkout ")
    next(b for b in test.button if b.label == "Save").click().run()
    assert not test.exception, test.exception
    assert _changes(fake) == [
        ("catalog__describe", (1, "public.orders", None, "Every checkout"))
    ]

    test.selectbox(key="describe-public.orders").set_value("status").run()
    assert test.text_area[0].value == "Mine"
    next(b for b in test.button if b.label == "Use the automatic one").click().run()
    assert _changes(fake)[-1] == (
        "catalog__describe",
        (1, "public.orders", "status", None),
    )


def test_a_column_without_a_name_is_not_the_table():
    fake = _fake(describe=None)
    nameless = {**fake.answers["catalog__table"]["columns"][0], "name": ""}
    fake.answers["catalog__table"]["columns"].append(nameless)
    test = _open_page(fake, table="public.orders")
    box = test.selectbox(key="describe-public.orders")
    assert box.options[0] == "The table itself"
    box.select_index(len(box.options) - 1).run()
    test.text_area[0].set_value("Amount")
    next(b for b in test.button if b.label == "Save").click().run()
    assert not test.exception, test.exception
    assert _changes(fake) == [("catalog__describe", (1, "public.orders", "", "Amount"))]


def test_a_source_that_disappears_gives_way_to_the_one_asked_about():
    fake = _fake()
    books = {**STOCK, "id": 3, "name": "books"}
    fake.answers["sources__all"] = [SHOP, STOCK, books]
    test = _open_page(fake)
    test.session_state["active_source"] = "stock"
    test.selectbox(key="tables-source").set_value("books").run()
    fake.answers["sources__all"] = [SHOP, STOCK]
    test.run()
    assert test.selectbox(key="tables-source").value == "stock"


def test_an_empty_description_is_not_saved():
    fake = _fake()
    test = _open_page(fake, table="public.orders")
    test.text_area[0].set_value(" ")
    next(b for b in test.button if b.label == "Save").click().run()
    assert test.error[0].value == "Write a description first."
    assert not _changes(fake)


def test_an_admin_accepts_and_rejects_links():
    fake = _fake(set_relationship=None, add_relationship={})
    test = _open_page(fake)
    _click(test, "reject-7")
    # Accepted as it is, a link Datalyst is not sure of would still not be used.
    _click(test, "accept-8")
    assert _changes(fake) == [
        ("catalog__set_relationship", (1, 7, "rejected")),
        ("catalog__add_relationship", (1, "public.orders.code", "public.customers.id")),
    ]


def test_an_admin_adds_a_link():
    from ui.views.catalog.add_link import add_link

    fake = _fake(add_relationship={})
    assert "Add link" in _labels(_open_page(fake))
    test = _dialog(fake, add_link, 1)
    _click(test, "add-link")
    assert test.error[0].value == "Choose both columns."
    test.selectbox(key="link-child-table").set_value("public.orders").run()
    test.selectbox(key="link-child-column-public.orders").set_value("status").run()
    test.selectbox(key="link-parent-table").set_value("public.customers").run()
    test.selectbox(key="link-parent-column-public.customers").set_value("id").run()
    _click(test, "add-link")
    assert _changes(fake) == [
        (
            "catalog__add_relationship",
            (1, "public.orders.status", "public.customers.id"),
        )
    ]


def test_an_admin_adds_changes_and_deletes_terms():
    from ui.views.catalog.edit_term import edit_term

    fake = _fake(save_term={}, delete_term=None)
    test = _open_page(fake)
    assert "Add term" in _labels(test) and "Edit" in _labels(test)
    _click(test, "delete-term-3")

    test = _dialog(fake, edit_term, 1)
    _save(test)
    assert test.error[0].value == "Enter the term and what it means."
    test.text_input[0].set_value(" Revenue ")
    test.text_area[0].set_value("Paid orders")
    _save(test)

    test = _dialog(fake, edit_term, 1, TERM)
    assert test.text_input[0].disabled
    test.text_area[0].set_value("After tax")
    _save(test)
    assert _changes(fake) == [
        ("catalog__delete_term", (1, "Net/gross")),
        ("catalog__save_term", (1, "Revenue", "Paid orders", None)),
        ("catalog__save_term", (1, "Net/gross", "After tax", None)),
    ]


def test_names_with_a_slash_reach_the_right_address():
    seen = []

    def handler(request):
        seen.append((request.method, request.url.raw_path.decode()))
        return httpx.Response(204)

    client = make_client(handler)
    client.catalog.describe(1, "main.in/out", "P/E", "x")
    client.catalog.describe(1, "main.in/out", None, None)
    client.catalog.delete_term(1, "P/E ratio")
    assert seen == [
        ("PUT", "/api/sources/1/tables/main.in%2Fout/columns/P%2FE/description"),
        ("PUT", "/api/sources/1/tables/main.in%2Fout/description"),
        ("DELETE", "/api/sources/1/glossary/P%2FE%20ratio"),
    ]


@pytest.mark.parametrize(
    ("result", "note"),
    [
        ({"truncated": False, "more_rows": False}, "3 rows"),
        ({"truncated": True, "more_rows": False}, "3 rows. Long values are cut."),
        ({"truncated": True, "more_rows": True}, "Only the first 3 rows; there are"),
        # Saved before answers said which of the two it was.
        ({"truncated": True}, "Only the first 3 rows; there are"),
    ],
)
def test_a_cut_answer_says_what_is_missing(result, note):
    from ui.results.result import rows_note

    assert rows_note({"row_count": 3, **result}).startswith(note)


def test_a_page_link_closes_the_menu_on_a_phone_only():
    def body():
        from ui.sidebar import style

        style()

    test = _page(FakeClient(), body).run()
    assert not test.exception, test.exception
    scripts = [h.proto.body for h in test.get("html") if "<script>" in h.proto.body]
    assert len(scripts) == 1
    for part in ("innerWidth < 768", "stPageLink-NavLink", "stSidebarCollapseButton"):
        assert part in scripts[0]
