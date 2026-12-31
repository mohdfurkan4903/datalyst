"""ClickHouse gives 0 or the year 1970 where there is no row before or after."""

import pytest

from datalyst.agent import AnalystAgent
from datalyst.catalog.query_tables import missing_neighbours
from datalyst.core.models import Column, DataSchema, Table
from tests.unit.fakes import FakeDataSource, RecordingLLM, sql_reply

SHOP = DataSchema(
    tables=[
        Table(
            schema_name="shop",
            name="orders",
            columns=[
                Column(name="customer_id", data_type="Int32", nullable=False),
                Column(name="ordered_at", data_type="DateTime", nullable=False),
                Column(name="paid_at", data_type="DateTime", nullable=True),
            ],
        )
    ]
)
WINDOW = "PARTITION BY customer_id ORDER BY ordered_at"
ALL_ROWS = "ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING"
LONGEST_GAP = """SELECT max(days) FROM (SELECT age('day', {before}, ordered_at) AS days
    FROM shop.orders)"""


def check(value, window=WINDOW, rest=""):
    sql = f"SELECT {value} OVER ({window}) FROM shop.orders{rest}"
    return missing_neighbours(sql, SHOP, "clickhouse", "shop")


@pytest.mark.parametrize(
    ("value", "window"),
    [
        ("lagInFrame(ordered_at)", WINDOW),
        ("lagInFrame(ordered_at, 2)", WINDOW),
        ("leadInFrame(ordered_at)", f"{WINDOW} {ALL_ROWS}"),
    ],
)
def test_finds_a_neighbour_that_is_1970_when_it_is_missing(value, window):
    assert "toNullable(ordered_at)" in check(value, window)


@pytest.mark.parametrize("value", ["leadInFrame(toNullable(ordered_at))"])
def test_finds_a_row_after_that_the_window_never_reaches(value):
    assert ALL_ROWS in check(value)
    assert ALL_ROWS in check(value, "w", f" WINDOW w AS ({WINDOW})")


@pytest.mark.parametrize(
    ("value", "window", "rest"),
    [
        ("lagInFrame(toNullable(ordered_at))", WINDOW, ""),
        ("lagInFrame(paid_at)", WINDOW, ""),
        ("lagInFrame(ordered_at, 1, ordered_at)", WINDOW, ""),
        ("leadInFrame(toNullable(ordered_at))", f"{WINDOW} {ALL_ROWS}", ""),
        (
            "leadInFrame(paid_at)",
            "w",
            f" WINDOW w AS ({WINDOW} {ALL_ROWS})",
        ),
        ("sum(customer_id)", WINDOW, ""),
    ],
)
def test_leaves_right_neighbours_alone(value, window, rest):
    assert check(value, window, rest) is None


def test_leaves_other_databases_alone():
    sql = f"SELECT lag(ordered_at) OVER ({WINDOW}) FROM shop.orders"
    assert missing_neighbours(sql, SHOP, "postgres", "shop") is None


def test_the_agent_asks_once_to_correct_it():
    wrong = LONGEST_GAP.format(before=f"lagInFrame(ordered_at) OVER ({WINDOW})")
    right = wrong.replace(
        "lagInFrame(ordered_at)", "lagInFrame(toNullable(ordered_at))"
    )
    datasource = FakeDataSource()
    datasource.sql_dialect = "clickhouse"
    datasource.default_schema = "shop"
    llm = RecordingLLM(sql_reply(wrong), sql_reply(right))

    state = AnalystAgent(llm, datasource).run("The longest gap in days?", SHOP)

    assert state["attempts"] == 2
    assert "toNullable" in datasource.executed[0]
    assert "year 1970" in llm.prompts[-1]
