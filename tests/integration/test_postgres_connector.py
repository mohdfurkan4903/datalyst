import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from urllib.parse import urlsplit

import psycopg
import pytest

from datalyst.connectors.postgres import PostgresDataSource
from datalyst.core.exceptions import (
    DatabaseBusyError,
    DatabaseUnreachableError,
    QueryExecutionError,
    UnsafeQueryError,
)
from datalyst.core.models import TableRef
from datalyst.core.rows import CUT, MAX_CELL_CHARS

pytestmark = pytest.mark.integration


def test_reads_schema_with_keys(datasource):
    schema = datasource.get_schema()

    assert {t.qualified_name for t in schema.tables} >= {
        "public.customers",
        "public.products",
        "public.orders",
        "public.order_items",
    }
    orders = schema.get_table("public.orders")
    assert orders.primary_key == ["id"]
    assert any(
        fk.column == "customer_id" and fk.references_table == "public.customers"
        for fk in orders.foreign_keys
    )


def test_executes_select(datasource):
    result = datasource.execute("SELECT count(*) AS total FROM public.orders")

    assert result.columns == ["total"]
    assert result.rows == [[2000]]
    assert result.row_count == 1
    assert result.truncated is False


def test_truncates_to_max_rows(datasource):
    result = datasource.execute("SELECT id FROM public.orders")

    assert result.row_count == 50
    assert len(result.rows) == 50
    assert result.truncated is True


def test_long_values_are_cut_and_the_order_is_kept(datasource):
    result = datasource.execute(
        "SELECT n AS id, repeat('é', 300000) AS body, "
        "json_build_object('k', repeat('x', 500000)) AS doc, "
        "decode(repeat('ab', 500000), 'hex') AS raw, ARRAY[n] AS list "
        "FROM generate_series(1, 3) AS n ORDER BY n DESC -- largest first"
    )
    assert result.columns == ["id", "body", "doc", "raw", "list"]
    assert [(row[0], row[4]) for row in result.rows] == [(3, [3]), (2, [2]), (1, [1])]
    for row in result.rows:
        assert row[1] == "é" * MAX_CELL_CHARS + CUT
        assert row[2].endswith(CUT) and len(row[2]) == MAX_CELL_CHARS + len(CUT)
        assert row[3] == b"\xab" * MAX_CELL_CHARS
    assert result.truncated and not result.more_rows


def test_columns_with_one_name_keep_their_values(datasource):
    result = datasource.execute("SELECT 1 AS n, 'a' AS n, 'b'::text AS n")
    assert result.columns == ["n", "n", "n"] and result.rows == [[1, "a", "b"]]


def test_statement_timeout(datasource):
    with pytest.raises(QueryExecutionError, match="maximum execution time"):
        datasource.execute("SELECT pg_sleep(5)")


def test_read_only_transaction_blocks_writes_even_without_validator(datasource):
    with pytest.raises(QueryExecutionError, match="read-only"):
        datasource.execute("CREATE TEMP TABLE scratch (id int)")


def test_validate_then_execute(datasource):
    query = datasource.validate(
        "SELECT name FROM public.customers ORDER BY id LIMIT 3;"
    )
    assert datasource.execute(query).row_count == 3

    with pytest.raises(UnsafeQueryError):
        datasource.validate("DELETE FROM public.orders")


def test_bad_query_raises_execution_error(datasource):
    with pytest.raises(QueryExecutionError, match="does not exist"):
        datasource.execute("SELECT missing_column FROM public.orders")


def test_pool_recovers_after_failed_query(datasource):
    with pytest.raises(QueryExecutionError):
        datasource.execute("SELECT 1/0")
    assert datasource.execute("SELECT 1").rows == [[1]]


def test_reads_descriptions_and_sample_values(datasource):
    orders = datasource.get_schema().get_table("public.orders")
    status = next(c for c in orders.columns if c.name == "status")

    assert orders.description == "One row per checkout by a customer"
    assert "revenue" in status.description
    assert set(status.sample_values) == {"pending", "paid", "shipped", "cancelled"}
    assert all(not c.sample_values for c in orders.columns if c.name != "status")


def test_schema_without_sample_values(database_url):
    from datalyst.connectors.postgres import PostgresDataSource

    with PostgresDataSource(database_url, sample_values=False) as ds:
        orders = ds.get_schema().get_table("public.orders")

    assert all(not c.sample_values for c in orders.columns)


def test_dates_python_cannot_hold_are_shown_as_text(datasource):
    result = datasource.execute(
        "SELECT 'infinity'::date, '-infinity'::timestamp, 'infinity'::timestamptz, "
        "'0044-03-15 BC'::date, '2025-01-02'::date, ARRAY['infinity'::date], "
        "int4range(1, 5), daterange('2025-01-01', 'infinity'), "
        "'24:00'::time, '24:00+02'::timetz"
    )
    row = result.model_dump(mode="json")["rows"][0]
    assert row == [
        "infinity",
        "-infinity",
        "infinity",
        "0044-03-15 BC",
        "2025-01-02",
        ["infinity"],
        "[1, 5)",
        "[2025-01-01, infinity)",
        "24:00:00",
        "24:00:00+02",
    ]


def test_an_empty_answer_still_has_its_columns(datasource):
    result = datasource.execute(
        'SELECT id, id, status AS "Å" FROM public.orders WHERE false'
    )
    assert result.columns == ["id", "id", "Å"]
    assert result.rows == [] and result.truncated is False


def test_a_huge_answer_is_cut_and_the_connection_stays_usable(datasource):
    result = datasource.execute("SELECT repeat('x', 50000000) AS big")
    assert len(result.rows[0][0]) < 200_000
    # Every one leaves a stream unfinished; the pool must not run dry or go stale.
    for _ in range(12):
        many = datasource.execute("SELECT o.id FROM public.orders o, public.orders p")
        assert many.truncated and many.row_count == 50
    assert datasource.execute("SELECT 1 AS n").rows == [[1]]


def test_errors_in_the_middle_of_an_answer_are_reported(datasource):
    with pytest.raises(QueryExecutionError, match="division by zero"):
        datasource.execute("SELECT 1 / (5 - i) FROM generate_series(1, 9) i")


def test_months_are_not_turned_into_days(datasource):
    rows = datasource.execute(
        "SELECT interval '1 month 3 days', interval '2 years 1 month -4 hours', "
        "interval '3 days 02:00', NULL::interval"
    ).rows
    assert rows == [
        [
            "1 month 3 days",
            "2 years 1 month -04:00:00",
            timedelta(days=3, hours=2),
            None,
        ]
    ]


def test_an_unreachable_database_is_reported_as_such_when_syncing():
    url = "postgresql://a:b@127.0.0.1:1/x"
    with (
        PostgresDataSource(url, connect_timeout_seconds=1) as source,
        pytest.raises(DatabaseUnreachableError),
    ):
        source.fingerprints()


def test_a_server_that_refuses_is_reported_before_the_time_limit():
    started = time.monotonic()
    with (
        PostgresDataSource("postgresql://a:b@127.0.0.1:1/x") as source,
        pytest.raises(DatabaseUnreachableError),
    ):
        source.execute("SELECT 1")
    assert time.monotonic() - started < 5


def test_a_server_that_is_slow_to_connect_is_waited_for(database_url, monkeypatch):
    connect = psycopg.Connection.connect

    def slow_connect(*args, **kwargs):
        time.sleep(3)
        return connect(*args, **kwargs)

    monkeypatch.setattr(psycopg.Connection, "connect", slow_connect)
    with PostgresDataSource(database_url) as source:
        assert source.execute("SELECT 1").rows == [[1]]


def test_a_busy_pool_is_not_an_unreachable_database(database_url):
    with PostgresDataSource(
        database_url, pool_max_size=1, connect_timeout_seconds=0.5
    ) as source:
        with (
            source._connection.read_only_cursor(),
            pytest.raises(DatabaseBusyError, match="busy with other questions"),
        ):
            source.execute("SELECT 1")
        assert source.execute("SELECT 1").rows == [[1]]


def test_a_connection_cut_during_a_query_is_no_fault_of_the_query(
    database_url, shop_admin
):
    with PostgresDataSource(database_url) as source, ThreadPoolExecutor(1) as pool:
        running = pool.submit(source.execute, "SELECT count(*) FROM pg_sleep(20)")
        find = "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE query LIKE"
        for _ in range(100):
            if shop_admin.execute(
                f"{find} 'SELECT count(*) FROM pg_sleep(20)%'"
            ).rowcount:
                break
            time.sleep(0.05)
        with pytest.raises(DatabaseUnreachableError) as raised:
            running.result(10)
        # The server's own words, or the driver's when it notices first.
        words = ("terminating connection", "closed the connection")
        assert any(known in raised.value.reason for known in words)
        assert source.execute("SELECT 1").rows == [[1]]


def test_no_connection_is_told_apart_from_a_table_that_cannot_be_read():
    with PostgresDataSource(
        "postgresql://u:p@127.0.0.1:1/db", connect_timeout_seconds=0.5
    ) as source:
        table = TableRef(schema_name="public", name="orders")
        for read in (source.get_schema, lambda: source.sample_rows(table)):
            with pytest.raises(DatabaseUnreachableError):
                read()


def test_several_hosts_with_a_port_each(database_url):
    server = urlsplit(database_url)
    hosts = f"127.0.0.1:1,{server.hostname}:{server.port}"
    url = database_url.replace(f"{server.hostname}:{server.port}", hosts)
    with PostgresDataSource(url) as source:
        source.check()
        assert source.execute("SELECT 1").rows == [[1]]


def test_a_database_that_is_back_answers_at_once(database_url):
    with PostgresDataSource(
        "postgresql://u:p@127.0.0.1:1/db", connect_timeout_seconds=2
    ) as source:
        with pytest.raises(DatabaseUnreachableError):
            source.execute("SELECT 1")
        time.sleep(2)  # without a limit, the next attempt would be 3 seconds away
        source._connection._pool.conninfo = database_url
        assert source.execute("SELECT 1").rows == [[1]]


def test_the_note_about_days_is_true(datasource):
    two_hours = "TIMESTAMP '2026-01-02 01:00' - TIMESTAMP '2026-01-01 23:00'"
    result = datasource.execute(
        f"SELECT DATE '2026-01-02' - DATE '2026-01-01', EXTRACT(DAY FROM {two_hours}), "
        f"EXTRACT(EPOCH FROM {two_hours}) / 86400"
    )
    assert [round(float(value), 4) for value in result.rows[0]] == [1, 0, 0.0833]
