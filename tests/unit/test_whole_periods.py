"""Only whole months are compared: the first and the last one can be cut off."""

from datetime import date

import pytest

from datalyst.agent.wording.checking import Sources, problem_with
from datalyst.agent.wording.facts import facts_about
from datalyst.core.models import QueryResult

TODAY = date(2026, 12, 27)
MONTHS = [["2026-09", 104], ["2026-10", 121], ["2026-11", 114], ["2026-12", 101]]


def _facts(query, rows=MONTHS):
    result = QueryResult(columns=["month", "buyers"], rows=rows, row_count=len(rows))
    return facts_about(result, query, TODAY)


@pytest.mark.parametrize(
    "start",
    [
        "date_trunc('month', now()) - interval '3 months'",
        "DATE_TRUNC('month', CURRENT_DATE - INTERVAL '3 months')",
        "(SELECT DATE_TRUNC('month', MAX(d)) - INTERVAL '3 months' FROM orders)",
        "DATE_TRUNC('year', now())",
        "DATETRUNC(month, DATEADD(month, -3, GETDATE()))",
        "toStartOfMonth(now() - INTERVAL 3 MONTH)",
        "date_trunc('month', now()) - INTERVAL 3 MONTH",
    ],
)
def test_months_that_start_on_the_first_are_whole(start):
    facts = _facts(f"SELECT date_trunc('month', d) FROM o WHERE d >= {start}")
    assert "buyers from 2026-09 to 2026-11: from 104 to 114, up by 10 (9.6%)." in facts
    assert not any("in part" in fact for fact in facts)


@pytest.mark.parametrize(
    "start",
    [
        "now() - interval '3 months'",
        "date_trunc('month', now()) - interval '100 days'",
        "date_trunc('day', now() - interval '3 months')",
    ],
)
def test_months_that_start_on_any_day_are_not(start):
    facts = _facts(f"SELECT date_trunc('month', d) FROM o WHERE d >= {start}")
    assert any("2026-09 may be counted only in part" in fact for fact in facts)


def test_the_first_week_can_be_cut_by_the_start_of_a_month():
    weeks = [["2026-W45", 9], ["2026-W46", 20], ["2026-W47", 22], ["2026-W48", 21]]
    facts = _facts(
        "... WHERE d >= date_trunc('month', now() - interval '1 mon')", weeks
    )
    assert any("2026-W45 may be counted only in part" in fact for fact in facts)


def _problem(text, facts):
    return problem_with(text, Sources([str(MONTHS), *facts], "SELECT", len(MONTHS)))


def test_a_text_does_not_compare_a_month_that_is_not_over():
    facts = _facts("SELECT")
    assert "2026-12 isn't over yet, so its buyers (101 so far) can't be compared." in (
        facts
    )
    for text in (
        "From September to December, buyers went from 104 to 101.",
        "Buyers fell from 114 in November to 101 in December.",
        "Buyers fell from 114 to just 101.",
    ):
        assert "isn't over yet" in _problem(text, facts)
    for text in (
        "Buyers went from 104 to 114. December isn't over yet, with 101 so far.",
        "Buyers were between 104 and 121. December has 101 so far.",
    ):
        assert _problem(text, facts) is None


def test_a_month_that_ends_with_the_same_number_can_be_compared():
    rows = [["2026-10", 90], ["2026-11", 101], ["2026-12", 101]]
    assert _problem("Buyers went from 90 to 101.", _facts("SELECT", rows)) is None
