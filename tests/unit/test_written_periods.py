"""Months, quarters and weeks in the ways that queries write them."""

from datetime import date

import pytest

from datalyst.agent.wording.checking import Sources, problem_with
from datalyst.agent.wording.facts import facts_about
from datalyst.core.models import QueryResult

TODAY = date(2026, 12, 12)
QUERY = "SELECT month, SUM(total) FROM orders GROUP BY 1"
ISO = ["2026-09", "2026-10", "2026-11", "2026-12"]


def _facts(times, amounts=(100, 110, 120, 30), called="month"):
    rows = [list(row) for row in zip(times, amounts, strict=True)]
    result = QueryResult(columns=[called, "revenue"], rows=rows, row_count=len(rows))
    return facts_about(result, QUERY, TODAY)


@pytest.mark.parametrize(
    "times",
    [
        ["Sep 2026", "Oct 2026", "Nov 2026", "Dec 2026"],
        ["September 2026", "October 2026", "November 2026", "December 2026"],
        ["September 2026", "October   2026", "November  2026", "December  2026"],
        ["SEP-2026", "OCT-2026", "NOV-2026", "DEC-2026"],
        ["2026-9", "2026-10", "2026-11", "2026-12"],
        ["2026/09", "2026/10", "2026/11", "2026/12"],
        ["09/2026", "10/2026", "11/2026", "12/2026"],
        ["9-2026", "10-2026", "11-2026", "12-2026"],
    ],
)
def test_months_are_compared_however_they_are_written(times):
    assert _facts(times) == _facts(ISO)
    assert "2026-12 isn't over yet, so its revenue (30 so far) can't be compared." in (
        _facts(times)
    )


@pytest.mark.parametrize(
    ("times", "iso"),
    [
        (["Q1 2026", "Q2 2026", "Q3 2026"], ["2026-Q1", "2026-Q2", "2026-Q3"]),
        (["2025 Q4", "2026 Q1", "2026 Q2"], ["2025-Q4", "2026-Q1", "2026-Q2"]),
        (["2026-W8", "2026-W9", "2026-W10"], ["2026-W08", "2026-W09", "2026-W10"]),
    ],
)
def test_so_are_quarters_and_weeks(times, iso):
    amounts = (100, 110, 120)
    assert _facts(times, amounts) == _facts(iso, amounts)
    assert any("up by" in fact for fact in _facts(times, amounts))


@pytest.mark.parametrize(
    "names",
    [
        ["Dec 2026", "Nov 2026", "Black Friday", "Oct 2026"],
        ["2026-9", "2026-13", "2026-10", "2026-11"],
        ["May", "June", "July", "August"],
        ["1/2", "2/2", "3/2", "4/2"],
        ["12-2026", "A-2026", "11-2026", "10-2026"],
    ],
)
def test_other_names_stay_names(names):
    assert not any(" from " in fact for fact in _facts(names))


def test_numbers_of_invoices_are_no_months():
    facts = _facts(["9-2026", "10-2026", "11-2026", "12-2026"], called="invoice_no")
    assert not any(" from " in fact or "over yet" in fact for fact in facts)


def test_a_text_can_not_compare_a_month_that_is_not_over():
    times = ["Sep 2026", "Oct 2026", "Nov 2026", "Dec 2026"]
    facts = _facts(times)
    sources = Sources([f"{times} 100 110 120 30", *facts], QUERY, len(times))
    assert problem_with("Revenue fell from 120 in Nov 2026 to 30 in Dec 2026.", sources)
