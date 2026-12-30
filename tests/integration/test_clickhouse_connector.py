import datetime
import decimal
from concurrent.futures import ThreadPoolExecutor

import pytest

from datalyst.config import Settings
from datalyst.connectors import create_datasource
from datalyst.connectors.clickhouse import ClickHouseDataSource
from datalyst.core.exceptions import (
    AnswerTooLargeError,
    ConfigurationError,
    QueryExecutionError,
)
from datalyst.core.models import ColumnRef, TableKind, TableRef
from datalyst.core.rows import CUT, MAX_CELL_CHARS
from datalyst.enrichment.pipeline import profile, relationships
from tests.integration.clickhouse_shop import PASSWORD

pytestmark = pytest.mark.integration


def ref(shop, name: str) -> TableRef:
    return TableRef(schema_name=shop.name, name=name)


def test_reads_tables_types_keys_and_comments(clickhouse_source, clickhouse_shop):
    shop = clickhouse_shop
    schema = clickhouse_source.get_schema()
    assert {t.qualified_name for t in schema.tables} == {
        *(
            f"{shop.name}.{name}"
            for name in (
                "customers",
                "products",
                "orders",
                "order_items",
                "visits",
                "customer_orders",
                "daily_orders",
            )
        ),
        f"{shop.ops}.Sales Targets",
    }
    customers = schema.get_table(f"{shop.name}.customers")
    columns = {c.name: c for c in customers.columns}
    assert customers.description == "People who have bought something"
    assert customers.primary_key == ["id"]  # one row per key, once merged
    assert columns["country"].description == "ISO country code"
    assert columns["country"].data_type == "String"
    orders = schema.get_table(f"{shop.name}.orders")
    assert orders.primary_key == []  # only a sort order
    assert orders.row_estimate == 2000
    assert {c.name for c in orders.columns if c.nullable} == {"coupon"}
    items = schema.get_table(f"{shop.name}.order_items")
    assert items.columns[-1].name == "total"  # computed, and left out of SELECT *
    assert schema.get_table(f"{shop.name}.customer_orders").kind == TableKind.VIEW
    assert (
        schema.get_table(f"{shop.name}.daily_orders").kind
        == TableKind.MATERIALIZED_VIEW
    )


def test_describes_only_the_tables_asked_for(clickhouse_source, clickhouse_shop):
    targets = TableRef(schema_name=clickhouse_shop.ops, name="Sales Targets")
    wanted = [ref(clickhouse_shop, "orders"), targets]
    many = wanted + [ref(clickhouse_shop, f"missing'_{i}") for i in range(2500)]
    found = clickhouse_source.describe_tables(many)
    assert {t.name for t in found} == {"orders", "Sales Targets"}
    assert clickhouse_source.describe_tables([]) == []


def test_the_database_in_the_address_is_the_one_shown(clickhouse_shop):
    with ClickHouseDataSource(clickhouse_shop.url()) as source:
        assert {t.schema_name for t in source.get_schema().tables} == {
            clickhouse_shop.name
        }
        assert source.execute("SELECT count() FROM orders").rows == [[2000]]


def test_answers_like_a_standard_database(clickhouse_source, clickhouse_shop):
    def rows(query: str) -> list:
        return clickhouse_source.execute(query).rows

    stored = clickhouse_shop.admin.query(
        f"SELECT count() FROM {clickhouse_shop.name}.customers"
    )
    assert stored.result_rows == [(130,)]  # 30 old versions are still there
    assert rows("SELECT count() FROM customers") == [[100]]
    assert rows(
        "SELECT count() FROM customers c LEFT JOIN orders o ON o.customer_id = c.id "
        "WHERE o.id IS NULL"
    ) == [[10]]
    assert rows("SELECT 1 UNION SELECT 1") == [[1]]
    assert rows("SELECT count() FROM visits WHERE visited_at < '2025-03-02'") == [[23]]


def test_values_can_all_be_sent_to_the_browser(clickhouse_source):
    result = clickhouse_source.execute(
        "SELECT toDecimal64('1.50', 2), NULL, toUInt256(3), true, toIPv4('1.2.3.4'), "
        "toUUID('61f0c404-5cb3-11e7-907b-a6006ad3dba0'), map('a', [1]), "
        "tuple(1, 'b'), toFixedString('DE', 2), toDate('2025-01-02'), "
        "toDateTime64('2025-01-02 03:04:05.678', 3, 'UTC'), nan, unhex('FF00'), "
        "CAST('x', 'Enum8(\\'x\\' = 1)'), 'ünï', '%s {a}'"
    )
    assert result.rows[0][:11] == [
        decimal.Decimal("1.50"),
        None,
        3,
        True,
        "1.2.3.4",
        "61f0c404-5cb3-11e7-907b-a6006ad3dba0",
        {"a": [1]},
        [1, "b"],
        "DE",
        datetime.date(2025, 1, 2),
        datetime.datetime(2025, 1, 2, 3, 4, 5, 678000),
    ]
    assert result.rows[0][-3:] == ["x", "ünï", "%s {a}"]
    result.model_dump_json()


def test_a_long_value_is_cut_and_a_huge_answer_is_refused(clickhouse_source):
    result = clickhouse_source.execute("SELECT 1 AS id, repeat('x', 900000) AS body")
    assert result.rows == [[1, "x" * MAX_CELL_CHARS + CUT]]
    assert result.truncated and not result.more_rows

    with pytest.raises(AnswerTooLargeError, match="fewer columns"):
        clickhouse_source.execute(
            "SELECT repeat('x', 900000) AS body FROM numbers(50) ORDER BY number"
        )
    assert clickhouse_source.execute("SELECT 1 AS n").rows == [[1]]


def test_only_the_rows_that_are_shown_are_read(clickhouse_source):
    many = clickhouse_source.execute(
        "SELECT number FROM numbers(1000000) ORDER BY number DESC"
    )
    assert many.row_count == 50 and many.more_rows
    assert many.rows[0] == [999_999]
    own = clickhouse_source.execute("SELECT number FROM numbers(100) LIMIT 3 OFFSET 5")
    assert own.rows == [[5], [6], [7]] and not own.truncated


def test_truncates_to_max_rows(clickhouse_source):
    result = clickhouse_source.execute("SELECT id FROM orders")
    assert (result.row_count, result.truncated) == (50, True)
    exact = clickhouse_source.execute("SELECT id FROM orders LIMIT 50")
    assert (exact.row_count, exact.truncated) == (50, False)
    empty = clickhouse_source.execute("SELECT id FROM orders WHERE id = 0")
    assert (empty.columns, empty.rows) == (["id"], [])


def test_a_slow_query_is_stopped(clickhouse_source):
    with pytest.raises(QueryExecutionError, match="execution time"):
        clickhouse_source.execute("SELECT count() FROM numbers(1000000000000)")
    assert clickhouse_source.execute("SELECT 2").rows == [[2]]


def test_errors_are_explained(clickhouse_source):
    for query, message in (
        ("SELECT * FROM nope", "relation .*nope.* does not exist"),
        ("SELECT nope FROM orders", "column nope does not exist"),
        ("SELECT intDiv(1, 0)", "ivision by zero"),
        ("SELECT orders FROM daily_orders", "-Merge function"),
    ):
        with pytest.raises(QueryExecutionError, match=message) as caught:
            clickhouse_source.execute(query)
        assert "(version" not in str(caught.value)
    assert clickhouse_source.execute(
        "SELECT countMerge(orders) FROM daily_orders"
    ).rows == [[2000]]


def test_a_user_who_may_do_anything_still_cannot(clickhouse_shop):
    """The validator stops these first; this proves ClickHouse does too."""
    shop = clickhouse_shop
    user = f"{shop.reader}_all"
    shop.admin.command(f"CREATE USER {user} IDENTIFIED BY '{PASSWORD}'")
    shop.admin.command(f"GRANT CURRENT GRANTS ON *.* TO {user}")
    try:
        with ClickHouseDataSource(shop.url(user)) as source:
            for query in (
                "INSERT INTO products SELECT * FROM products",
                "DROP TABLE products",
                "SELECT * FROM url('http://127.0.0.1:8123/ping', LineAsString)",
                "SELECT * FROM remote('127.0.0.1', system.one)",
                "SELECT 1 SETTINGS readonly = 0",
            ):
                with pytest.raises(QueryExecutionError, match="readonly mode"):
                    source.execute(query)
            assert source.execute("SELECT count() FROM products").rows == [[40]]
    finally:
        shop.admin.command(f"DROP USER {user}")


def test_a_user_who_may_not_change_settings_works_too(clickhouse_shop):
    shop = clickhouse_shop
    user = f"{shop.reader}_locked"
    shop.admin.command(
        f"CREATE USER {user} IDENTIFIED BY '{PASSWORD}' SETTINGS readonly = 1"
    )
    shop.admin.command(f"GRANT SELECT ON {shop.name}.* TO {user}")
    try:
        with ClickHouseDataSource(shop.url(user)) as source:
            source.check()
            assert source.execute("SELECT count() FROM orders").rows == [[2000]]
            assert source.sample_rows(ref(shop, "orders"), 5).row_count == 5
    finally:
        shop.admin.command(f"DROP USER {user}")


def test_check_reports_the_real_reason(clickhouse_shop):
    good = clickhouse_shop.url()
    for url, message in (
        (clickhouse_shop.url(password="nope"), "Login failed"),
        (clickhouse_shop.url(database="nope"), "no database 'nope'"),
        (good.replace(f":{clickhouse_shop.port}/", ":1/"), "refused"),
        (good + "?secure=true", "usually 8443"),
        ("clickhouse://u:p@no.such.host.invalid/x", "Could not find the server"),
    ):
        with (
            ClickHouseDataSource(url, connect_timeout_seconds=5) as source,
            pytest.raises(QueryExecutionError, match=message),
        ):
            source.check()
    with pytest.raises(ConfigurationError, match="native protocol"):
        ClickHouseDataSource("clickhouse://u:p@h:9000/x")


def test_fingerprints_change_only_for_the_altered_table(
    clickhouse_source, clickhouse_shop
):
    def prints():
        return {f.table.name: f.fingerprint for f in clickhouse_source.fingerprints()}

    products = f"{clickhouse_shop.name}.products"
    before = prints()
    clickhouse_shop.admin.command(f"ALTER TABLE {products} ADD COLUMN sku String")
    try:
        after = prints()
    finally:
        clickhouse_shop.admin.command(f"ALTER TABLE {products} DROP COLUMN sku")
    assert [n for n in before if before[n] != after[n]] == ["products"]
    assert prints() == before


def test_samples_every_kind_of_table(clickhouse_source, clickhouse_shop):
    items = clickhouse_source.sample_rows(ref(clickhouse_shop, "order_items"), 25)
    assert items.row_count == 25 and items.columns[-1] == "total"
    view = clickhouse_source.sample_rows(ref(clickhouse_shop, "customer_orders"), 5)
    assert view.row_count == 5
    daily = clickhouse_source.sample_rows(ref(clickhouse_shop, "daily_orders"), 5)
    assert (daily.columns, daily.row_count) == (["day"], 5)
    with pytest.raises(QueryExecutionError, match="does not exist"):
        clickhouse_source.sample_rows(ref(clickhouse_shop, "nope"))


def test_a_big_table_is_sampled_beyond_its_first_rows(
    clickhouse_source, clickhouse_shop
):
    table = f"{clickhouse_shop.name}.events"
    clickhouse_shop.admin.command(
        f"CREATE TABLE {table} ENGINE = MergeTree ORDER BY id AS "
        "SELECT number AS id, toString(number) AS name FROM numbers(3000000)"
    )
    try:
        sample = clickhouse_source.sample_rows(ref(clickhouse_shop, "events"), 200)
        assert sample.row_count == 200
        assert max(row[0] for row in sample.rows) > 1_000_000
        stats = clickhouse_source.column_stats(ref(clickhouse_shop, "events"))
        assert {s.column: s.distinct for s in stats} == {
            "id": 3_000_000,
            "name": 3_000_000,
        }
    finally:
        clickhouse_shop.admin.command(f"DROP TABLE {table}")


def test_queues_are_left_alone(clickhouse_source, clickhouse_shop):
    table = f"{clickhouse_shop.name}.incoming"
    clickhouse_shop.admin.command(
        f"CREATE TABLE {table} (a String) ENGINE = Kafka SETTINGS "
        "kafka_broker_list = '127.0.0.1:1', kafka_topic_list = 't', "
        "kafka_group_name = 'g', kafka_format = 'JSONEachRow'"
    )
    try:
        names = {t.name for t in clickhouse_source.get_schema().tables}
        assert "incoming" not in names and "orders" in names
    finally:
        clickhouse_shop.admin.command(f"DROP TABLE {table}")


def test_top_values_and_containment(clickhouse_source, clickhouse_shop):
    def column(table: str, name: str) -> ColumnRef:
        return ColumnRef(table=ref(clickhouse_shop, table), column=name)

    status = clickhouse_source.top_values(column("orders", "status"))
    assert {v.value: v.count for v in status} == {
        "pending": 500,
        "paid": 500,
        "shipped": 500,
        "cancelled": 500,
    }
    category = clickhouse_source.top_values(column("products", "category"))
    assert {v.value for v in category} == {"books", "toys", "garden", "kitchen"}
    # 0 stands for "nobody" here, and a UInt64 can refer to a UInt32.
    visits = clickhouse_source.containment(
        column("visits", "customer_id"), column("customers", "id")
    )
    assert visits.ratio == 1.0 and visits.sampled == 80
    wrong = clickhouse_source.containment(
        column("orders", "id"), column("products", "id")
    )
    assert wrong.ratio < 0.1


def test_joins_are_found_without_any_declared_keys(clickhouse_source, clickhouse_shop):
    schema = clickhouse_source.get_schema()
    for table in schema.tables:
        found = profile(clickhouse_source, table)
        for column in table.columns:
            column.profile = found.profiles[column.name]
    prefix = f"{clickhouse_shop.name}."
    links = {
        (
            r.child.qualified_name.removeprefix(prefix),
            r.parent.qualified_name.removeprefix(prefix),
        )
        for r in relationships(clickhouse_source, schema)
    }
    assert links == {
        ("orders.customer_id", "customers.id"),
        ("order_items.order_id", "orders.id"),
        ("order_items.product_id", "products.id"),
        ("visits.customer_id", "customers.id"),
    }


def test_registered_and_told_the_version(clickhouse_shop):
    with create_datasource(clickhouse_shop.url(), Settings()) as source:
        assert isinstance(source, ClickHouseDataSource)
        name, version = source.dialect.split()
        assert name == "ClickHouse" and float(version) >= 24


def test_parallel_queries_share_the_pool(clickhouse_shop):
    with (
        ClickHouseDataSource(clickhouse_shop.url(), pool_max_size=3) as source,
        ThreadPoolExecutor(8) as pool,
    ):
        counts = list(
            pool.map(
                lambda i: source.execute(
                    f"SELECT count() FROM orders WHERE id > {i}"
                ).rows[0][0],
                range(24),
            )
        )
    assert counts == [2000 - i for i in range(24)]


def test_the_notes_about_wrong_numbers_are_true(clickhouse_source):
    result = clickhouse_source.execute(
        "SELECT toDecimal64(1, 2) / 3, toFloat64(toDecimal64(1, 2)) / toFloat64(3)"
    )
    assert [round(float(value), 4) for value in result.rows[0]] == [0.33, 0.3333]

    two_hours = "toDateTime('2026-01-01 23:00:00'), toDateTime('2026-01-02 01:00:00')"
    result = clickhouse_source.execute(
        f"SELECT dateDiff('day', {two_hours}), age('day', {two_hours}), "
        f"dateDiff('second', {two_hours}) / 86400"
    )
    assert [round(float(value), 4) for value in result.rows[0]] == [1, 0, 0.0833]


def test_the_note_about_the_rows_before_and_after_is_true(clickhouse_source):
    all_rows = "ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING"
    result = clickhouse_source.execute(
        "SELECT number, lagInFrame(number + 5) OVER (ORDER BY number), "
        "lagInFrame(toNullable(number + 5)) OVER (ORDER BY number), "
        "leadInFrame(number + 5) OVER (ORDER BY number), "
        f"leadInFrame(toNullable(number + 5)) OVER (ORDER BY number {all_rows}) "
        "FROM numbers(2) ORDER BY number"
    )
    assert result.rows == [[0, 0, None, 0, 6], [1, 5, 5, 0, None]]
