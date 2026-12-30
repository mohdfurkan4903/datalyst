from datetime import date
from decimal import Decimal

from evals.cases import EvalCase
from evals.compare import exact_match, lenient_match


def test_row_order_is_ignored():
    assert exact_match([(1, "a"), (2, "b")], [(2, "b"), (1, "a")])


def test_column_order_matters_for_exact_but_not_lenient():
    assert not exact_match([("a", 1)], [(1, "a")])
    assert lenient_match([("a", 1)], [(1, "a")])


def test_numbers_compare_after_rounding():
    assert exact_match([(Decimal("2.50"),)], [(2.5,)])
    assert exact_match([(1,)], [(1.0,)])
    assert exact_match([(0.333333333,)], [(Decimal("0.33333"),)])
    assert not exact_match([(2.51,)], [(2.5,)])


def test_dates_compare_by_value():
    assert exact_match([(date(2024, 1, 2),)], [(date(2024, 1, 2),)])


def test_extra_columns_pass_only_lenient():
    predicted = [(1, "Alice"), (2, "Bob")]
    gold = [("Alice",), ("Bob",)]
    assert not exact_match(predicted, gold)
    assert lenient_match(predicted, gold)


def test_missing_rows_or_columns_fail_both():
    assert not lenient_match([("Alice",)], [("Alice",), ("Bob",)])
    assert not lenient_match([("Alice",)], [("Alice", 1)])
    assert not lenient_match([], [(1,)])


def test_two_empty_results_match():
    assert exact_match([], [])
    assert lenient_match([], [])


def test_duplicates_are_ignored_like_bird():
    assert exact_match([(1,), (1,)], [(1,)])


def test_prompt_adds_evidence_only_when_asked():
    case = EvalCase("1", "db", "How many?", "SELECT 1", evidence="count = rows")
    assert case.prompt(with_evidence=False) == "How many?"
    assert case.prompt(with_evidence=True) == "How many?\nHint: count = rows"
    assert EvalCase("2", "db", "Q", "S").prompt(with_evidence=True) == "Q"


def _result(**overrides):
    from evals.runner import CaseResult

    return CaseResult(
        **{
            "id": "1",
            "db": "d",
            "difficulty": "",
            "question": "q",
            "gold_sql": "SELECT 1",
            "predicted_sql": "SELECT 1",
            "agent_error": None,
            "eval_error": None,
            "exact": False,
            "lenient": False,
            "category": "",
            "gold_tables": ["orders"],
            "seen_tables": ["public.orders"],
            "attempts": 1,
            "duration_ms": 1.0,
            "gold_rows": 1,
            "predicted_rows": 1,
            **overrides,
        }
    )


def test_categories():
    from evals.runner import categorize

    assert categorize(_result(exact=True)) == "correct"
    assert categorize(_result(lenient=True)) == "presentation"
    assert categorize(_result()) == "wrong_result"
    assert categorize(_result(seen_tables=["public.users"])) == "retrieval_miss"
    assert categorize(_result(predicted_sql=None, agent_error="boom")) == "sql_error"
    assert categorize(_result(agent_error="Declined: no")) == "declined"


def test_table_names_skip_ctes_and_keep_bare_names():
    from evals.runner import table_names

    query = (
        "WITH recent AS (SELECT * FROM public.orders) "
        "SELECT * FROM recent JOIN Customers c ON true"
    )
    assert table_names(query) == ["customers", "orders"]


def test_sample_is_fixed_and_spread_over_databases():
    from evals.datasets import sample

    cases = [EvalCase(f"{db}-{n}", db, "q", "s") for db in "abc" for n in range(10)]
    picked = sample(cases, 6)
    assert picked == sample(cases, 6)
    assert sorted(c.db for c in picked) == ["a", "a", "b", "b", "c", "c"]


def test_lenient_accepts_display_rounding():
    assert not exact_match([(16.36,)], [(Decimal("16.3551"),)])
    assert lenient_match([(16.36,)], [(Decimal("16.3551"),)])
    assert not lenient_match([(16.4,)], [(Decimal("16.3551"),)])


def test_rate_limits_are_not_recorded_as_answers():
    from evals.runner import RATE_LIMITED

    assert RATE_LIMITED.search("Error code: 429 - Rate limit reached for model")
    assert RATE_LIMITED.search("You exceeded your current quota")
    assert not RATE_LIMITED.search('column "rate" does not exist')


def test_spaces_at_the_end_of_a_text_do_not_matter():
    assert exact_match([("Monday   ",)], [("Monday",)])
