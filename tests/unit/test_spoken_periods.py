"""What a chart over time says about months, and about the one that isn't over yet."""

from datetime import date

import pytest

from ui.speech import chart, chart_sentence
from ui.speech.periods import is_last_running

TODAY = date(2026, 12, 12)


@pytest.fixture(autouse=True)
def on_12_december(monkeypatch):
    class Today(date):
        @classmethod
        def today(cls):
            return TODAY

    monkeypatch.setattr(chart, "date", Today)


def _said(times, amounts, **more):
    rows = [list(row) for row in zip(times, amounts, strict=True)]
    return chart_sentence({"columns": ["month", "revenue"], "rows": rows, **more})


def test_a_month_that_is_not_over_is_no_drop():
    """12 days of December beside whole months would sound like a loss."""
    months = [f"2026-{month:02}-01" for month in (9, 10, 11, 12)]
    assert _said(months, [100, 110, 120, 30]) == (
        "Revenue went up from 100 to 120 between September 2026 and November 2026. "
        "December 2026 isn't over yet. The highest is November 2026, with 120, and "
        "the lowest is September 2026, with 100."
    )


def test_months_that_are_over_are_all_compared():
    months = [f"2026-{month:02}-01T00:00:00Z" for month in (8, 9, 10, 11)]
    said = _said(months, [100, 110, 120, 30])
    assert "went down from 100 to 30 between August 2026 and November 2026" in said
    assert "isn't over" not in said


def test_nothing_is_left_out_of_some_of_the_rows():
    months = [f"2026-{month:02}-01" for month in (9, 10, 11, 12)]
    said = _said(months, [100, 110, 120, 30], more_rows=True)
    assert "the lowest is December 2026, with 30" in said


@pytest.mark.parametrize(
    ("times", "is_running"),
    [
        (["2025", "2026"], True),
        (["2024", "2025"], False),
        (["2026-Q3", "2026-Q4"], True),
        (["2026-Q2", "2026-Q3"], False),
        (["2026-W49", "2026-W50"], True),
        (["2026-W48", "2026-W49"], False),
        (["202611", "202612"], True),
        (["2026-10", "2026-11"], False),
        (["2026-07-01", "2026-10-01"], True),  # quarters
        (["2025-01-01", "2026-01-01"], True),  # years
        (["2026-11-30", "2026-12-07"], True),  # weeks
        (["2026-11-23", "2026-11-30"], False),
        (["2026-12-11", "2026-12-12"], True),
        (["2026-12-10", "2026-12-11"], False),
        (["2026-12-12T09:00:00", "2026-12-12T10:00:00"], False),
        (["0000-00-00", "2026-12-12"], False),
        (["Jan", "Feb"], False),
    ],
)
def test_which_period_is_not_over(times, is_running):
    assert is_last_running(times, TODAY) is is_running
