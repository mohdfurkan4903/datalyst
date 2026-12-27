"""Answers in plain English: what is calculated for the model, and which of its texts
are shown."""

from datetime import date
from decimal import Decimal

import pytest

from datalyst.agent.wording import AnswerWriter
from datalyst.agent.wording.checking import LONGEST_TEXT
from datalyst.agent.wording.facts import facts_about
from datalyst.agent.wording.numbers import numbers_not_in
from datalyst.agent.wording.periods import is_unfinished
from datalyst.agent.wording.shown_rows import MOST_CHARACTERS, MOST_ROWS, show_rows
from datalyst.core.models import Column, DataSchema, QueryResult, Table
from tests.unit.fakes import RecordingLLM

TODAY = date(2026, 8, 20)
NOTHING_KNOWN = DataSchema()


def _result(columns, rows, **more):
    return QueryResult(columns=columns, rows=rows, row_count=len(rows), **more)


def _facts(columns, rows, query="", **more):
    return "\n".join(facts_about(_result(columns, rows, **more), query, TODAY))


def test_a_series_is_compared_from_its_first_to_its_last_period():
    facts = _facts(["year", "sales"], [[2025, 900], [2024, 1200], [2023, 1000]])
    assert "sales from 2023 to 2025: from 1,000 to 900, down by 100 (10%)." in facts
    assert "sales from 2024 to 2025: from 1,200 to 900, down by 300 (25%)." in facts
    assert "highest 1,200 for 2024, lowest 900 for 2025" in facts


def test_a_period_that_is_not_over_is_not_compared():
    rows = [[date(2026, 6, 1), 100], [date(2026, 7, 1), 150], [date(2026, 8, 1), 20]]
    facts = _facts(["month", "sales"], rows)
    assert "2026-08-01 isn't over yet" in facts
    assert "from 100 to 150, up by 50 (50%)" in facts
    assert "to 20," not in facts


@pytest.mark.parametrize(
    ("moments", "unfinished"),
    [
        (["2025", "2026"], True),
        (["2024", "2025"], False),
        (["2026-07", "2026-08"], True),
        (["202607", "202608"], True),
        (["2026-06", "2026-07"], False),
        (["2026-01-01", "2026-04-01", "2026-07-01"], True),
        (["2025-10-01", "2026-01-01", "2026-04-01"], False),
        (["2024-01-01", "2025-01-01", "2026-01-01"], True),
        (["2026-Q2", "2026-Q3"], True),
        (["2026-Q1", "2026-Q2"], False),
        (["2026-W33", "2026-W34"], True),
        (["2026-W32", "2026-W33"], False),
        (["2026-08-18", "2026-08-19"], False),
        (["2026-08-19", "2026-08-20"], True),
        (["2026-08-19T10:00:00", "2026-08-20T10:00:00"], True),
        (["2027-01-01"], True),
        (["2026-08-03", "2026-08-10", "2026-08-17"], True),
        (["2026-07-27", "2026-08-03", "2026-08-10"], False),
        (["2026-07-27T00:00:00", "2026-08-17T00:00:00"], True),
        (["2026-08-05", "2026-08-12", "2026-08-15"], False),
        (["2025-07-01", "2026-01-01", "2026-07-01"], True),
        (["2025-01-01", "2025-07-01", "2026-01-01"], False),
        (["2026-08-01", "9999-12-31"], True),
        (["0000-00-00", "2026-08-13"], False),
    ],
)
def test_which_periods_are_over(moments, unfinished):
    assert is_unfinished(moments, TODAY) is unfinished


def test_a_year_and_a_month_in_two_columns_are_a_point_in_time():
    rows = [[2026, 7, 150], [2026.0, 8.0, 20], [2026, 6, 100]]
    for columns in (["year", "month", "sales"], ["order_year", "order_month", "sales"]):
        facts = _facts(columns, rows)
        assert "2026-08 isn't over yet" in facts
        assert "sales from 2026-06 to 2026-07: from 100 to 150, up by 50" in facts
    strange = _facts(["year", "month", "sales"], [[2026, 13, 1], [2026, "May", 2]])
    assert "from" not in strange


def test_the_month_of_something_is_no_amount():
    facts = _facts(["order_month", "orders"], [[1, 5], [2, 9], [12, 7]])
    assert "highest 9 for 2, lowest 5 for 1" in facts and "order_month:" not in facts
    facts = _facts(["shop", "orders_last_month"], [["A", 5], ["B", 9], ["C", 7]])
    assert "highest 9 for B" in facts


def test_the_last_of_the_top_3_is_not_the_lowest():
    rows = [["UAE", 273], ["USA", 271], ["UK", 208]]
    facts = _facts(["country", "sales"], rows, "... ORDER BY 2 DESC LIMIT 3")
    assert "sales: highest 273 for UAE." in facts and "lowest" not in facts
    facts = _facts(["country", "sales"], rows[::-1], "... ORDER BY 2 LIMIT 3")
    assert "sales: lowest 208 for UK." in facts and "highest" not in facts
    mixed = [rows[1], rows[0], rows[2]]
    facts = _facts(["country", "sales"], mixed, "... ORDER BY 1 LIMIT 3")
    assert "highest" not in facts and "lowest" not in facts


def test_a_limit_that_was_not_reached_kept_all_rows():
    rows = [["UAE", 273], ["USA", 271], ["UK", 208]]
    columns = ["country", "sales"]
    assert "these are all of them" in _facts(columns, rows, "... LIMIT 100;")
    assert "There can be more" in _facts(columns, rows, "... LIMIT 3")
    inside = "SELECT ... FROM (SELECT ... LIMIT 100) AS recent GROUP BY 1"
    assert "There can be more" in _facts(columns, rows, inside)
    twice = "SELECT ... FROM (SELECT ... LIMIT 5) AS recent LIMIT 100"
    assert "There can be more" in _facts(columns, rows, twice)


@pytest.mark.parametrize(
    ("this", "last"),
    [
        ("this_month", "last_month"),
        ("revenue_this_year", "revenue_last_year"),
        ("current_week_orders", "previous_week_orders"),
    ],
)
def test_this_month_comes_after_last_month_and_is_not_over(this, last):
    fact = f"From {last} to {this}: from 100 to 90, down by 10 (10%)"
    not_over = f"{this} isn't over yet"
    for columns, row in (([this, last], [90, 100]), ([last, this], [100, 90])):
        facts = _facts(columns, [row])
        assert fact in facts and not_over in facts


def test_years_in_names_are_put_in_order():
    facts = _facts(["sales_2026", "sales_2025"], [[90, 100]])
    assert facts == "From sales_2025 to sales_2026: from 100 to 90, down by 10 (10%)."


def test_two_amounts_that_are_no_times_only_differ():
    facts = _facts(["books", "games"], [[80, 100]])
    assert facts == "games is higher than books by 20 (25%)."
    assert _facts(["books", "games"], [[80, 80]]) == "books and games are the same: 80."


def test_rows_without_a_name_are_still_told_apart():
    facts = _facts(["city", "orders"], [[None, 50], ["Rome", 20], ["Bonn", 1]])
    assert "highest 50 without a city, lowest 1 for Bonn" in facts
    assert "70.4% of the total orders is without a city." in facts


def test_the_first_month_of_the_last_12_months_is_not_compared():
    rows = [["2026-04", 9], ["2026-05", 100], ["2026-06", 90], ["2026-07", 120]]
    recent = "SELECT ... WHERE d >= now() - interval '3 months' GROUP BY 1"
    facts = _facts(["month", "orders"], rows, recent)
    assert "2026-04 may be counted only in part" in facts
    assert "from 100 to 120, up by 20 (20%)" in facts and "lowest 90" in facts
    facts = _facts(["month", "orders"], rows, "... WHERE d >= '2026-04-01'")
    assert "from 9 to 120" in facts
    facts = _facts(["month", "orders"], rows, "... WHERE d >= '2026-04-20'")
    assert "from 100 to 120" in facts


def test_two_rows_are_compared_with_each_other():
    rows = [["paid", 1225.09], ["shipped", 1263.35]]
    facts = _facts(["status", "avg_value"], rows)
    assert "for shipped is higher than for paid by 38.26 (3.1%)" in facts


def test_even_shares_are_not_worth_a_word():
    facts = _facts(["status", "orders"], [["a", 5], ["b", 5], ["c", 5]])
    assert "%" not in facts and "the same everywhere: 5" in facts


def test_numbers_are_shown_without_noise():
    shown = show_rows(_result(["a"], [[63982.0], [1225.0932448979593], [0.0123456]]))
    assert "[63982]" in shown and "[1225.09]" in shown and "[0.01235]" in shown


def test_shares_are_of_all_rows_only_when_there_are_no_others():
    rows = [["DE", 50], ["FR", 30], ["ES", 20]]
    facts = _facts(["country", "sales"], rows, "SELECT ... GROUP BY 1")
    assert "50% of the total sales is for DE" in facts
    assert "total 100" in facts
    for query in (
        "SELECT ... ORDER BY 2 DESC LIMIT 3",
        "SELECT TOP (3) ...",
        "SELECT ... FETCH FIRST 3 ROWS ONLY",
        "db.orders.aggregate([{ $limit: 3 }])",
    ):
        facts = _facts(["country", "sales"], rows, query)
        assert "%" not in facts and "total 100" not in facts
        assert "highest 50 for DE" in facts


def test_nothing_is_said_about_all_rows_when_only_some_were_read():
    facts = _facts(["n", "sales"], [["a", 1], ["b", 2]], more_rows=True)
    assert "More than 2 rows" in facts
    assert "highest 2" not in facts and "total 3" not in facts


@pytest.mark.parametrize(
    "name", ["avg_price", "conversion_rate", "pct", "stockBalance"]
)
def test_averages_and_rates_are_not_added_up(name):
    assert "total" not in _facts(["shop", name], [["a", 1.5], ["b", 2.5]])


@pytest.mark.parametrize("name", ["id", "customer_id", "zip", "year", "order_number"])
def test_numbers_that_name_something_are_no_amounts(name):
    assert "highest" not in _facts(["who", name], [["a", 2001], ["b", 2002]])


def test_one_row_with_two_amounts_is_compared():
    facts = _facts(["last_year", "this_year"], [[84000, Decimal(97860)]])
    assert "from 84,000 to 97,860, up by 13,860 (16.5%)" in facts


@pytest.mark.parametrize(
    ("columns", "rows"),
    [
        (["a"], [[None]]),
        (["a"], [[None], [None]]),
        (["a", "a"], [[1, 2], [3, 4]]),
        (["", "x"], [["", 0], ["", 0]]),
        (["year", "v"], [[None, 1], [2024, None], [2025, 3]]),
        (["m", "v"], [["2026-01", 0], ["2026-02", 5]]),
        (["v"], [[float("nan")], [1.5]]),
        (["v"], [[float("inf")], [1.5]]),
        (["v", "w"], [[-5, 10], [5, -10]]),
        (["d"], [[{"a": [1]}], [[1, 2]]]),
        (["flag"], [[True], [False]]),
        (["v"], [[Decimal("12345678901234567.89")], [Decimal("0.0000001")]]),
        ([], [[], []]),
    ],
)
def test_odd_rows_give_no_error(columns, rows):
    facts_about(_result(columns, rows), "", TODAY)
    show_rows(_result(columns, rows))


def test_a_change_from_nothing_or_from_a_loss_has_no_percentage():
    facts = _facts(["year", "profit"], [[2023, -500], [2024, 0], [2025, 450]])
    assert "from -500 to 450, up by 950." in facts
    assert "from 0 to 450, up by 450." in facts


@pytest.mark.parametrize(
    ("text", "unknown"),
    [
        ("Sales are 1,234,567.", []),
        ("Sales are about 1.2 million.", []),
        ("Sales are 1.23M.", []),
        ("Sales are 12.35 lakh.", []),
        ("Sales are 1.3 million.", ["1.3 million"]),
        ("Sales are 1,234,568.", ["1,234,568"]),
        ("They went down by 12.3%.", []),
        ("They went down by 12%.", []),
        ("They went down by 13%.", ["13%"]),
        ("On 14 March 2025 there were 3 orders.", []),
        ("Order ORD-1009 is the first of the top 5.", []),
        ("There were 77 more.", ["77"]),
        ("It fell to 500.", []),
        ("Twelve percent, or 98.6 percent.", ["98.6 percent"]),
    ],
)
def test_every_number_has_to_be_in_the_data(text, unknown):
    data = ['["2025-03-14", "ORD-1009", 1234567, 0.123, -500]']
    assert numbers_not_in(text, data, row_count=5) == unknown


def test_small_numbers_count_rows_only_when_there_are_so_many():
    assert numbers_not_in("There are 3 orders.", ["[4]"], row_count=1) == ["3"]


def test_a_percentage_is_not_a_count_of_rows_or_a_part_of_a_date():
    texts = ["10 rows, from 2026-12-07 to 2026-12-14", "100", "0.031"]
    assert numbers_not_in("Up 5%.", texts, 10) == ["5%"]
    assert numbers_not_in("Up 12% since 7 December.", texts, 10) == ["12%"]
    assert numbers_not_in("The top 5 make up 3.1%.", texts, 10) == []
    assert numbers_not_in("The 10% discount", ["discount 10"], 1) == []


def test_the_model_sees_only_so_much():
    wide = _result(["text"], [["x" * 5000]] * 100)
    shown = show_rows(wide)
    assert len(shown) < MOST_CHARACTERS + 200
    assert f"the first {MOST_ROWS}" in shown or "the first" in shown


CATALOG = DataSchema(
    description="Our shop. Amounts are in euros.",
    tables=[
        Table(
            schema_name="public",
            name="orders",
            description="One row per checkout",
            columns=[
                Column(name="status", data_type="text", description="P means paid"),
                Column(name="note", data_type="text", description="Not in the query"),
            ],
        ),
        Table(schema_name="public", name="staff", description="Not in the query"),
    ],
)
QUERY = "SELECT sum(amount) AS total FROM public.orders WHERE status = 'P'"
TOTAL = _result(["total"], [[1200]])


def _write(*replies, result=TOTAL, catalog=CATALOG, question="Total sales?"):
    llm = RecordingLLM(*replies)
    text = AnswerWriter(llm).write(question, QUERY, result, catalog)
    return text, llm


def test_the_model_gets_the_question_rows_and_notes_of_the_query():
    text, llm = _write("Paid orders add up to **1,200 euros**.")
    assert text == "Paid orders add up to 1,200 euros."
    [request] = llm.prompts
    for part in ("Total sales?", QUERY, "[1200]", "in euros", "P means paid"):
        assert part in request
    assert "Not in the query" not in request


def test_a_wrong_number_is_corrected_once():
    text, llm = _write("The total is 1,300.", "The total is 1,200.")
    assert text == "The total is 1,200."
    assert "1,300" in llm.prompts[1]


@pytest.mark.parametrize(
    "reply", ["The total is 1,300.", "", "It is 1,200. " + "x" * LONGEST_TEXT]
)
def test_without_a_good_text_there_is_none(reply):
    text, llm = _write(reply, reply)
    assert text is None
    assert len(llm.prompts) == 2


def test_a_currency_nobody_named_is_not_shown():
    text, _ = _write("It is $1,200.", "It is 1,200 dollars.", catalog=NOTHING_KNOWN)
    assert text is None
    text, _ = _write("It is 1,200.", catalog=NOTHING_KNOWN)
    assert text == "It is 1,200."


def test_a_failing_model_leaves_the_answer_without_a_text():
    writer = AnswerWriter(RecordingLLM())  # it raises
    assert writer.write("Total?", QUERY, TOTAL, CATALOG) is None


class Overloaded(RecordingLLM):
    """Fails at first."""

    def __init__(self, error, *replies):
        super().__init__(*replies)
        self.error = error
        self.calls = 0

    def invoke(self, messages):
        self.calls += 1
        if self.calls == 1:
            raise self.error
        return super().invoke(messages)


def test_a_short_failure_is_tried_again_but_not_a_limit():
    class RateLimitError(Exception):
        pass

    for error, text in ((OSError("503"), "It is 1,200."), (RateLimitError(), None)):
        llm = Overloaded(error, "It is 1,200.")
        assert AnswerWriter(llm).write("Total?", QUERY, TOTAL, CATALOG) == text


def test_nothing_is_asked_when_nothing_was_found():
    text, llm = _write("Nothing", result=_result(["a"], []))
    assert text is None and llm.prompts == []


COUNTED_ONCE_PER_ROW = {
    "with a name": "SELECT m, COUNT(DISTINCT customer_id) AS customers FROM o GROUP BY 1",
    "without AS": "SELECT m, count( distinct o.id ) customers FROM o GROUP BY m",
    "with a condition": "SELECT m, COUNT(DISTINCT CASE WHEN f(a, b) = 'x' THEN id END) "
    'AS "customers" FROM o GROUP BY m',
    "never empty": "SELECT m, COALESCE(COUNT(DISTINCT c.id), 0) AS customers FROM o",
    "in a WITH": "WITH t AS (SELECT m, COUNT(DISTINCT id) AS customers FROM o GROUP BY m) "
    "SELECT m, customers FROM t",
    "SQL Server": "SELECT m, COUNT_BIG(DISTINCT id) AS [customers] FROM o GROUP BY m",
    "ClickHouse": "SELECT m, uniqExact(id) AS customers FROM o GROUP BY m",
    "about": "SELECT m, APPROX_COUNT_DISTINCT(id) AS customers FROM o GROUP BY m",
    "MongoDB": 'db.o.aggregate([{$group: {_id: "$m", ids: {$addToSet: "$c"}}}, '
    '{$project: {customers: {$size: "$ids"}}}])',
}


@pytest.mark.parametrize(
    "query", COUNTED_ONCE_PER_ROW.values(), ids=COUNTED_ONCE_PER_ROW
)
def test_people_counted_once_per_month_are_not_added_up(query):
    """Who bought in two months is in both, and is still one customer."""
    rows = [["2025-01", 150], ["2025-02", 160], ["2025-03", 155]]
    assert "total" not in _facts(["m", "customers"], rows, query)


def test_a_count_without_a_name_is_not_added_up_either():
    query = "SELECT country, COUNT(DISTINCT customer_id) FROM orders GROUP BY country"
    facts = _facts(["country", "count"], [["DE", 5], ["FR", 3]], query)
    assert "total" not in facts


@pytest.mark.parametrize(
    "query",
    [
        "SELECT m, COUNT(*) AS orders, COUNT(DISTINCT c) AS customers FROM o GROUP BY m",
        "SELECT m, COUNT(DISTINCT c) AS customers, SUM(n) AS orders FROM o GROUP BY m",
        "SELECT DISTINCT m, orders FROM o",
    ],
)
def test_other_numbers_of_such_a_query_are_added_up(query):
    rows = [["DE", 5], ["FR", 3]]
    assert "orders: total 8" in _facts(["country", "orders"], rows, query)


def test_a_percentage_changes_by_percentage_points():
    """From 10% to 15% is not "up by 50%"."""
    rows = [["2025-01", 10.0], ["2025-02", 12.5], ["2025-03", 15.0]]
    facts = _facts(["month", "cancelled_percentage"], rows)
    assert "from 10 to 15, up by 5 percentage points." in facts
    assert "(" not in facts


def test_percentages_are_compared_in_percentage_points():
    facts = _facts(["country", "paid_pct"], [["DE", 20.0], ["FR", 30.0]])
    assert "paid_pct for FR is higher than for DE by 10 percentage points." in facts
    facts = _facts(["paid_percent", "cancelled_percent"], [[24.5, 26.3]])
    assert facts.endswith("by 1.8 percentage points.")
    facts = _facts(["percent_last_year", "percent_this_year"], [[15.0, 10.0]])
    assert "from 15 to 10, down by 5 percentage points" in facts


@pytest.mark.parametrize("name", ["conversion_rate", "paid_share", "ratio"])
def test_a_share_of_one_has_no_percentage_of_itself(name):
    facts = _facts(["month", name], [["2025-01", 0.1], ["2025-02", 0.15]])
    assert "from 0.1 to 0.15, up by 0.05." in facts


def test_other_rates_are_amounts():
    facts = _facts(["month", "hourly_rate"], [["2025-01", 20], ["2025-02", 25]])
    assert "up by 5 (25%)." in facts


def test_a_percentage_is_not_compared_with_an_amount():
    assert _facts(["orders", "paid_percentage"], [[490, 24.5]]) == ""


def test_a_loss_after_a_profit_is_no_percentage():
    facts = _facts(["month", "profit"], [["2025-01", 50], ["2025-02", -20]])
    assert "from 50 to -20, down by 70." in facts
