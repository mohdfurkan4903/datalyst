"""An admin's words, sorted by the AI model into what is kept about a source."""

import json

import pytest

from datalyst.core.models import (
    Column,
    DataSchema,
    ForeignKey,
    GlossaryTerm,
    SuggestedDescription,
    SuggestedLink,
    SuggestedTerm,
    Table,
)
from datalyst.services.describing.known_names import KnownNames, column_of
from datalyst.services.describing.reply import parse_suggestions
from datalyst.services.describing.shown_tables import MOST_CHARACTERS, show_source


def _table(name, *columns, schema="public", about=None, keys=()):
    return Table(
        schema_name=schema,
        name=name,
        description=about,
        foreign_keys=[
            ForeignKey(column=c, references_table=t, references_column=to)
            for c, t, to in keys
        ],
        columns=[
            Column(name=c, data_type="text", sample_values=["secret value"])
            for c in columns
        ],
    )


ORDERS = _table(
    "orders",
    "id",
    "customer_id",
    "product_id",
    "amt",
    about="One row per order",
    keys=[("customer_id", "public.customers", "id")],
)
CUSTOMERS = _table("customers", "id", "address.city")
PRODUCTS = _table("products", "id")
SHOP = DataSchema(description="Our shop", tables=[ORDERS, CUSTOMERS, PRODUCTS])
REVENUE = GlossaryTerm(
    term="Revenue", definition="All orders", sql_hint="SELECT sum(amt) FROM orders"
)


def read(reply, schema=SHOP, glossary=(REVENUE,)):
    return parse_suggestions(json.dumps(reply), schema, glossary)


def test_words_are_sorted_with_what_they_replace():
    found = read(
        {
            "source": "Sales in rupees",
            "tables": {
                "public.orders": {
                    "description": "One row per paid order",
                    "columns": {"amt": "Amount with tax"},
                }
            },
            "terms": {"revenue": "Paid orders only", "Churn": "No order in 90 days"},
            "links": [{"from": "public.orders.product_id", "to": "public.products.id"}],
            "not_placed": ["The warehouse in Pune"],
        }
    )
    assert found.descriptions == [
        SuggestedDescription(text="Sales in rupees", current="Our shop"),
        SuggestedDescription(
            table="public.orders",
            text="One row per paid order",
            current="One row per order",
        ),
        SuggestedDescription(
            table="public.orders", column="amt", text="Amount with tax"
        ),
    ]
    # The saved term keeps its name and its query.
    assert found.terms == [
        SuggestedTerm(
            term="Revenue",
            definition="Paid orders only",
            current="All orders",
            sql_hint="SELECT sum(amt) FROM orders",
        ),
        SuggestedTerm(term="Churn", definition="No order in 90 days"),
    ]
    assert found.links == [
        SuggestedLink(child="public.orders.product_id", parent="public.products.id")
    ]
    assert found.not_placed == ["The warehouse in Pune"]


def test_names_that_do_not_exist_are_given_back_and_not_guessed():
    found = read(
        {
            "tables": {
                "invoices": {"description": "Bills", "columns": {"no": "Number"}},
                "orders": {"columns": {"discount": "In percent", "AMT": "In rupees"}},
            },
            "links": [
                {"from": "orders.shop_id", "to": "shops.id"},
                {"from": "orders.id", "to": "orders.id"},
            ],
        }
    )
    assert [(d.table, d.column) for d in found.descriptions] == [
        ("public.orders", "amt")
    ]
    assert found.links == []
    assert found.not_placed == [
        "invoices: Bills",
        "invoices.no: Number",
        "public.orders.discount: In percent",
        "orders.shop_id belongs to shops.id",
        "orders.id belongs to orders.id",
    ]


def test_a_table_name_in_two_schemas_has_to_say_which():
    schema = DataSchema(
        tables=[_table("orders", "id"), _table("orders", "id", schema="archive")]
    )
    found = read({"tables": {"orders": {"description": "Old ones"}}}, schema)
    assert found.descriptions == [] and found.not_placed == ["orders: Old ones"]
    found = read({"tables": {"archive.orders": {"description": "Old ones"}}}, schema)
    assert [d.table for d in found.descriptions] == ["archive.orders"]


def test_names_that_differ_only_in_capitals_are_told_apart():
    names = KnownNames(DataSchema(tables=[_table("Orders", "Id"), _table("orders")]))
    assert names.table("public.Orders").name == "Orders"
    assert names.table("public.orders").name == "orders"
    assert names.table("public.ORDERS") is None
    both = _table("t", "Id", "id")
    assert column_of(both, "Id").name == "Id"
    assert column_of(both, "ID") is None


def test_a_column_with_dots_can_be_linked():
    link = {"from": "customers.address.city", "to": "public.products.id"}
    [found] = read({"links": [link]}).links
    assert found.child == "public.customers.address.city"


def test_nothing_new_is_not_suggested():
    found = read(
        {
            "source": " Our  shop ",
            "tables": {
                "public.orders": {
                    "description": "One row per order.",
                    "columns": {"amt": "  ", "id": None},
                }
            },
            "terms": {"REVENUE": "All orders", "x": None},
            "links": [
                {"from": "public.orders.customer_id", "to": "public.customers.id"}
            ],
        }
    )
    assert not (found.descriptions or found.terms or found.links or found.not_placed)


def test_text_that_can_not_be_saved_is_cleaned():
    found = read(
        {
            "source": "Sales\x00 in\n \ud83d rupees",
            "terms": {"?!": "Unclear", "a" * 201: "b"},
        }
    )
    assert found.descriptions[0].text == "Sales in rupees"
    assert found.terms == [] and found.not_placed == ["Unclear", "b"]
    assert len(read({"source": "a" * 5000}).descriptions[0].text) == 2000


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        ("I can't do that", "no JSON object"),
        ('{"source": ', "no JSON object"),
        ('{"tables": {"orders": }}', "invalid JSON"),
        ('{"tables": ["orders"]}', "unexpected shape at tables"),
        ('{"links": [{"from": "a"}]}', "unexpected shape at links.0.to"),
    ],
)
def test_an_unusable_reply_says_why(reply, reason):
    with pytest.raises(ValueError, match=reason):
        parse_suggestions(reply, SHOP, [])


def test_empty_parts_and_text_around_the_reply_are_fine():
    found = parse_suggestions(
        'Here you go:\n```json\n{"source": "Sales", "tables": null}\n```', SHOP, []
    )
    assert [d.text for d in found.descriptions] == ["Sales"]


def test_the_model_sees_names_and_descriptions_but_no_values():
    shown = show_source("shop", SHOP, [REVENUE], "anything")
    for part in (
        "Data source: shop",
        "Description: Our shop",
        "- Revenue: All orders",
        "Table public.orders -- One row per order",
        "  customer_id text -> public.customers.id",
    ):
        assert part in shown
    assert "secret value" not in shown


def test_in_a_big_source_the_tables_talked_about_are_shown_in_full():
    tables = [
        _table(f"t{n}", *[f"column_{n}_{c}" for c in range(40)]) for n in range(200)
    ]
    tables.append(_table("shipments", "carrier"))
    words = "Shipments has one row per parcel"
    shown = show_source("big", DataSchema(tables=tables), [], words)
    assert "Table public.shipments\n  carrier text" in shown
    in_full, names = shown.split("Other tables: ")
    assert len(in_full) < MOST_CHARACTERS + 1000
    assert "public.t199" in names and "public.shipments" not in names


def test_one_huge_table_is_still_shown():
    wide = _table("wide", *[f"a_long_column_name_{n}" for n in range(3000)])
    shown = show_source("big", DataSchema(tables=[wide]), [], "wide")
    assert "a_long_column_name_2999" in shown


def test_words_in_another_script_still_get_tables():
    shown = show_source("shop", SHOP, [], "ऑर्डर में हर बिक्री की एक पंक्ति है")
    assert "Table public.orders" in shown
