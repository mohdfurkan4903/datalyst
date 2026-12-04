import pytest

from datalyst.catalog import BM25TableSearch
from datalyst.catalog.search import abbreviates, tokenize
from datalyst.core.models import Column, DataSchema, Table
from tests.unit.fakes import large_schema, shop_tables


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("order_items", ["order", "item"]),
        ("OrderItems", ["order", "item"]),
        ("categories", ["category"]),
        ("How many customers are there?", ["customer"]),
        ("address", ["address"]),
    ],
)
def test_tokenize(text, expected):
    assert tokenize(text) == expected


def names(hits):
    return [hit.name for hit in hits]


def test_ranks_table_name_matches_first():
    hits = BM25TableSearch(large_schema()).search(["customers"], limit=3)

    assert names(hits)[0] == "public.customers"


def test_matches_sample_values():
    hits = BM25TableSearch(large_schema()).search(["electronics"], limit=3)

    assert names(hits) == ["public.products"]


def test_matches_descriptions():
    hits = BM25TableSearch(large_schema()).search(["account"], limit=3)

    assert names(hits) == ["public.customers"]


def test_no_match_returns_nothing():
    assert BM25TableSearch(large_schema()).search(["weather"], limit=5) == []


def test_respects_limit_and_sorts_by_score():
    hits = BM25TableSearch(DataSchema(tables=shop_tables())).search(
        ["order", "id"], limit=2
    )

    assert len(hits) == 2
    assert hits[0].score >= hits[1].score


def test_empty_schema():
    assert BM25TableSearch(DataSchema()).search(["anything"], limit=5) == []


@pytest.mark.parametrize(
    ("short", "word"),
    [
        ("emp", "employee"),
        ("prd", "product"),
        ("hdr", "header"),
        ("amt", "amount"),
        ("ctry", "country"),
        ("cat", "category"),
        ("sal", "salary"),
    ],
)
def test_abbreviations(short, word):
    assert abbreviates(short, word)


@pytest.mark.parametrize(
    ("short", "word"),
    [
        ("id", "identifier"),  # too short to mean anything
        ("mpe", "employee"),  # different first letter
        ("emx", "employee"),  # letters not in the word
        ("product", "product"),  # the same word is an exact match, not this
        ("202", "2024"),
    ],
)
def test_not_abbreviations(short, word):
    assert not abbreviates(short, word)


def _cryptic_schema() -> DataSchema:
    def table(name, *columns):
        return Table(
            schema_name="public",
            name=name,
            columns=[Column(name=c, data_type="text") for c in columns],
        )

    return DataSchema(
        tables=[
            table("emp", "emp_id", "emp_nm", "sal_amt"),
            table("cat_ref", "cat_cd", "cat_desc"),
            table("ord_hdr", "ord_no", "ord_dt"),
            table("employee_badges", "employee_id", "badge"),
        ]
    )


def test_cryptic_names_match_through_abbreviations():
    search = BM25TableSearch(_cryptic_schema())

    assert names(search.search(["average employee salary"], 5))[0] == "public.emp"
    assert names(search.search(["product categories"], 5)) == ["public.cat_ref"]
    assert names(search.search(["order headers"], 5)) == ["public.ord_hdr"]


def test_exact_words_outrank_abbreviations():
    hits = names(BM25TableSearch(_cryptic_schema()).search(["employee"], 5))

    assert hits[0] == "public.employee_badges"
    assert "public.emp" in hits
