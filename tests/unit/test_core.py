from decimal import Decimal

import pytest
from pydantic import ValidationError

from datalyst.api.schemas import AskRequest
from datalyst.core.exceptions import (
    AnswerTooLargeError,
    ConfigurationError,
    DatalystError,
    UnsupportedDataSourceError,
)
from datalyst.core.interfaces import DataSource
from datalyst.core.models import AnalysisResult, DataSchema, QueryResult, Table
from datalyst.core.names import chat_title, chosen_name
from datalyst.core.rows import CUT, Cut, put_back, take_rows
from datalyst.security.passwords import check_password_strength


def test_qualified_name():
    assert Table(schema_name="public", name="orders").qualified_name == "public.orders"


def test_get_table_is_case_insensitive():
    schema = DataSchema(tables=[Table(schema_name="public", name="orders")])
    assert schema.get_table("Public.Orders") is schema.tables[0]
    assert schema.get_table("public.missing") is None


def test_success_needs_result_and_no_error():
    result = QueryResult(columns=["n"], rows=[[1]], row_count=1)
    assert AnalysisResult(question="q", result=result).success is True
    assert AnalysisResult(question="q").success is False
    assert AnalysisResult(question="q", result=result, error="boom").success is False


def test_lists_are_not_shared_between_instances():
    a, b = Table(schema_name="s", name="a"), Table(schema_name="s", name="b")
    a.columns.append(None)  # type: ignore[arg-type]
    assert b.columns == []


def test_error_hierarchy():
    assert issubclass(UnsupportedDataSourceError, ConfigurationError)
    assert issubclass(ConfigurationError, DatalystError)


def test_datasource_cannot_be_instantiated_without_methods():
    class Incomplete(DataSource):
        dialect = "x"
        query_language = "x"

    with pytest.raises(TypeError):
        Incomplete()  # type: ignore[abstract]


@pytest.mark.parametrize(
    ("typed", "kept"),
    [
        ("sales", "sales"),
        ("sales_", "sales_"),  # allowed before, so left alone
        ("Uma's File", "umas-file"),
        ("  Sales 2024 (final) ", "sales-2024-final"),
        ("Café – Zürich", "cafe-zurich"),
        ("x" * 80, "x" * 63),
        ("uploads", "uploads"),
        ("बिक्री 2026", "बिक्री-2026"),
        ("  क्\u200dष / Ventes_été ", "क्ष-ventes_ete"),
        ("売上（最終）", "売上-最終"),
        ("ПРОДАЖИ", "продажи"),
        ("매출", "매출"),
        ("sales\u202e", "sales"),
    ],
)
def test_a_source_can_be_named_freely(typed, kept):
    assert chosen_name(typed) == kept


@pytest.mark.parametrize(
    "typed", ["", "???", "\u200d", "\u0301", "uploads-5", "Uploads 5", "uploads-५"]
)
def test_some_source_names_are_refused(typed):
    with pytest.raises(ConfigurationError):
        chosen_name(typed)


def test_no_more_rows_are_read_than_are_kept():
    read = []

    def rows():
        for number in range(100):
            read.append(number)
            yield (number,)

    assert take_rows(rows(), 3) == ([[0], [1], [2]], True, False)
    assert len(read) == 4
    assert take_rows([(1,), (2,)], 2) == ([[1], [2]], False, False)
    assert take_rows([], 2) == ([], False, False)


def test_huge_cells_and_results_are_cut():
    (cells,), more, cut = take_rows(
        [("x" * 10**6, b"y" * 10**6, ["z" * 10**6], "ok", None)], 5
    )
    assert (more, cut) == (False, True)
    assert cells[0].endswith(CUT) and cells[2].endswith(CUT)
    assert all(len(c) < 10**5 + 20 for c in cells[:3])
    assert cells[3:] == ["ok", None]

    rows, more, cut = take_rows((("x" * 90_000,) for _ in range(5000)), 5000)
    assert (more, cut) == (True, False)
    assert 1 < len(rows) < 250


def test_a_cut_answer_says_what_is_missing():
    whole = take_rows([(1,)], 5).result(["n"], 0)
    assert (whole.truncated, whole.more_rows, whole.row_count) == (False, False, 1)
    fewer = take_rows([(1,), (2,)], 1).result(["n"], 0)
    assert (fewer.truncated, fewer.more_rows, fewer.row_count) == (True, True, 1)
    shorter = take_rows([("x" * 10**6,)], 5).result(["text"], 0)
    assert (shorter.truncated, shorter.more_rows) == (True, False)


def test_rows_read_before_the_answer_got_too_large_are_kept():
    def rows(before):
        yield from [(1,)] * before
        raise AnswerTooLargeError

    assert take_rows(rows(2), 5) == ([[1], [1]], True, False)
    with pytest.raises(AnswerTooLargeError, match="fewer columns or rows"):
        take_rows(rows(0), 5)


def test_starts_of_long_values_go_back_to_their_column():
    found = [(1, "ok", None, None, None), (2, None, None, "long", b"by")]
    rows = list(put_back(found, [1, 2], 3))
    assert rows == [[1, "ok", None], [2, Cut("long"), Cut(b"by")]]
    kept, _, cut = take_rows(rows, 5)
    assert kept == [[1, "ok", None], [2, "long" + CUT, b"by"]] and cut


def test_any_value_a_driver_returns_can_be_sent():
    from datetime import date
    from decimal import Decimal

    class Range:
        def __str__(self):
            return "[1, 5)"

    row = [Range(), [Range(), date(2025, 1, 2)], {1: Decimal("2.5")}, {"a"}]
    result = QueryResult(columns=list("abcd"), rows=[row], row_count=1)
    assert result.model_dump(mode="json")["rows"] == [
        ["[1, 5)", ["[1, 5)", "2025-01-02"], {"1": 2.5}, ["a"]]
    ]


def test_long_numbers_are_sent_with_every_digit():
    values = [
        Decimal("123456789012345678901234567890.123"),
        Decimal(12345678901234567890),
        Decimal("10.50"),
        Decimal("3.3333333333333333"),
    ]
    sent = QueryResult(columns=list("abcd"), rows=[values], row_count=1)
    assert sent.model_dump(mode="json")["rows"] == [
        ["123456789012345678901234567890.123", 12345678901234567890, 10.5, 10 / 3]
    ]


@pytest.mark.parametrize(
    ("typed", "kept"),
    [
        ("  Sales \n\t 2026 ", "Sales 2026"),
        ("बिक्री रिपोर्ट", "बिक्री रिपोर्ट"),
        ("👨\u200d👩\u200d👧 family", "👨\u200d👩\u200d👧 family"),
        ("a\x00b\x07c\ud800", "abc"),
        ("0", "0"),
        ("?", "?"),
        ("<b>*x*</b>", "<b>*x*</b>"),
        ("x" * 80 + "  ", "x" * 80),
    ],
)
def test_a_chat_keeps_the_name_it_is_given(typed, kept):
    assert chat_title(typed) == kept


@pytest.mark.parametrize(
    "typed",
    ["", "   ", "\n\t", "\x00", "\u00a0", "\u200b\u200d", "\u2800", "\u3164", "\ufe0f"],
)
def test_a_chat_needs_a_name_one_can_see(typed):
    with pytest.raises(ConfigurationError, match="Give the chat a name"):
        chat_title(typed)


def test_a_chat_name_has_a_most_length():
    with pytest.raises(ConfigurationError, match="at most 80"):
        chat_title("x" * 81)


@pytest.mark.parametrize(
    "text", ["\u200b\u200d", " \u3164 ", "\u2060", "\x00", "\ufeff"]
)
def test_what_nobody_can_see_is_not_a_question(text):
    with pytest.raises(ValidationError):
        AskRequest(question=text)


def test_what_can_be_seen_is_kept():
    for text in ("कितने?", "?", "👩\u200d💻", " a\u200bb "):
        assert AskRequest(question=text).question == text.strip()


@pytest.mark.parametrize("password", [" " * 12, "\u3000" * 12, "\u200b" * 12, "short"])
def test_weak_passwords_are_refused(password):
    with pytest.raises(ConfigurationError):
        check_password_strength(password)


def test_a_sentence_is_a_fine_password():
    check_password_strength("  my long password  ")
