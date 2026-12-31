"""What the model is told about a database, so that its numbers are right."""

import sqlite3

import duckdb
import pytest

from datalyst.agent.prompts import render_system_prompt
from datalyst.connectors.clickhouse import ClickHouseDataSource
from datalyst.connectors.files import FilesDataSource
from datalyst.connectors.mysql import MySQLDataSource
from datalyst.connectors.postgres import PostgresDataSource
from datalyst.connectors.sqlite import SQLiteDataSource
from datalyst.connectors.sqlserver import SqlServerDataSource


@pytest.mark.parametrize(
    ("source", "advice"),
    [
        (ClickHouseDataSource, "toFloat64(total)"),
        (FilesDataSource, "date_sub('day', start, end)"),
        (MySQLDataSource, "TIMESTAMPDIFF(DAY, start, end)"),
        (PostgresDataSource, "EXTRACT(DAY FROM later - earlier)"),
        (SQLiteDataSource, "1.0 * a / b"),
        (SqlServerDataSource, "AVG(1.0 * column)"),
    ],
)
def test_the_notes_reach_the_model_as_rules_of_their_own(source, advice):
    prompt = render_system_prompt("a database", "SQL", query_guide=source.query_guide)
    rules = [line for line in prompt.splitlines() if advice in line]
    assert rules
    assert all(line.startswith("- ") for line in source.query_guide.splitlines())


def test_the_note_about_whole_numbers_in_sqlite_is_true():
    row = sqlite3.connect(":memory:").execute("SELECT 1 / 3, 1.0 * 1 / 4").fetchone()
    assert row == (0, 0.25)


def test_the_note_about_days_in_files_is_true():
    two_hours = "TIMESTAMP '2026-01-01 23:00', TIMESTAMP '2026-01-02 01:00'"
    row = (
        duckdb.connect()
        .execute(
            f"SELECT date_diff('day', {two_hours}), date_sub('day', {two_hours}), "
            f"date_sub('second', {two_hours}) / 86400"
        )
        .fetchone()
    )
    assert [round(value, 4) for value in row] == [1, 0, 0.0833]
