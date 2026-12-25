import pytest
from clickhouse_connect.driver.exceptions import DatabaseError

from datalyst.connectors.clickhouse import (
    ClickHouseDataSource,
    ClickHouseQueryValidator,
)
from datalyst.connectors.clickhouse.address import Address
from datalyst.connectors.clickhouse.errors import explain_error
from datalyst.connectors.clickhouse.introspection import (
    build_schema,
    key_columns,
    literal,
    shown_type,
    unwrap,
)
from datalyst.connectors.clickhouse.profiling import (
    is_unique,
    quote,
    sample_rows_sql,
    top_values_sql,
)
from datalyst.core.connection import ConnectionSettings, TlsSettings
from datalyst.core.exceptions import ConfigurationError, UnsafeQueryError
from datalyst.core.models import ColumnRef, TableRef
from datalyst.enrichment.profiler import type_family

URL = "clickhouse://ro:pw@ch.example.com/sales"


@pytest.mark.parametrize(
    ("url", "port", "mode"),
    [
        ("clickhouse://u:p@h/db", 8123, None),
        ("clickhouse://u:p@h:8443/db", 8443, "verify-full"),
        ("clickhouse://u:p@h/db?secure=true", 8443, "verify-full"),
        ("clickhouse://u:p@h:9999/db?secure=1", 9999, "verify-full"),
        ("clickhouse://u:p@x.eu.aws.clickhouse.cloud/db", 8443, "verify-full"),
        ("clickhouse://u:p@h/db?sslmode=require", 8443, "require"),
        ("clickhouse://u:p@h:8443/db?sslmode=disable", 8443, None),
    ],
)
def test_reads_the_port_and_encryption(url, port, mode):
    address = Address.parse(url)
    assert (address.port, address.tls_mode) == (port, mode)


def test_reads_the_user_and_database():
    address = Address.parse("clickhouse://a%40x:p%2Fw@h/my%20db")
    assert (address.user, address.password) == ("a@x", "p/w")
    assert address.database == "my db"
    bare = Address.parse("clickhouse://h")
    assert (bare.user, bare.password, bare.database) == ("default", "", None)


def test_the_encryption_chosen_in_the_form_wins_over_the_address():
    address = Address.parse(URL + "?secure=true", TlsSettings(mode="require"))
    assert address.tls_mode == "require"


@pytest.mark.parametrize(
    ("connection", "message"),
    [
        ({"url": "clickhouse://u@h:9000/db"}, "usually 8123"),
        ({"url": "clickhouse://u@h:9440/db"}, "usually 8443"),
        ({"url": URL + "?sslmode=maybe"}, "Unknown sslmode"),
        ({"url": URL, "tls": {"mode": "prefer"}}, "another port"),
        ({"url": URL, "cloud_auth": {"provider": "aws"}}, "not supported"),
    ],
)
def test_refuses_what_cannot_work(connection, message):
    with pytest.raises(ConfigurationError, match=message):
        ClickHouseDataSource(ConnectionSettings(**connection))


def test_which_databases_are_read():
    assert ClickHouseDataSource(URL)._databases == ["sales"]
    everything = ClickHouseDataSource("clickhouse://u@h")
    assert (everything._databases, everything.default_schema) == ([], "default")
    one = ClickHouseDataSource("clickhouse://u@h", include_schemas=["web"])
    assert one.default_schema == "web"
    named = ClickHouseDataSource(URL, include_schemas=["web", "ops"])
    assert (named._databases, named.default_schema) == (["web", "ops"], "sales")


@pytest.mark.parametrize(
    ("stored", "plain", "nullable", "family"),
    [
        ("LowCardinality(Nullable(String))", "String", True, "text"),
        ("LowCardinality(String)", "String", False, "text"),
        ("Nullable(UInt64)", "UInt64", True, "integer"),
        ("Int256", "Int256", False, "integer"),
        ("Decimal(10, 2)", "Decimal(10, 2)", False, "decimal"),
        ("Float64", "Float64", False, "decimal"),
        ("DateTime64(3, 'UTC')", "DateTime64(3, 'UTC')", False, "temporal"),
        ("Enum8('a' = 1)", "Enum8('a' = 1)", False, "text"),
        ("FixedString(2)", "FixedString(2)", False, "text"),
        ("Array(Nullable(String))", "Array(Nullable(String))", False, "other"),
        ("UUID", "UUID", False, "uuid"),
        ("Bool", "Bool", False, "boolean"),
    ],
)
def test_types(stored, plain, nullable, family):
    assert unwrap(stored) == (plain, nullable)
    assert type_family(plain) == family


def test_a_long_enum_is_shown_by_name_only():
    values = ", ".join(f"'value {i}' = {i}" for i in range(100))
    assert shown_type(f"Enum16({values})") == "Enum16"


def test_only_engines_with_one_row_per_key_have_a_primary_key():
    def key(engine: str, sorting_key: str) -> list[str]:
        table = {
            "database": "d",
            "name": "t",
            "engine": engine,
            "comment": "",
            "total_rows": 1,
            "sorting_key": sorting_key,
        }
        column = {"database": "d", "table": "t", "type": "Int8", "comment": ""}
        columns = [{**column, "name": name} for name in ("a", "b")]
        return build_schema([table], columns).tables[0].primary_key

    assert key("MergeTree", "a") == []
    assert key("ReplacingMergeTree", "a") == ["a"]
    assert key("ReplicatedReplacingMergeTree", "a, b") == ["a", "b"]
    assert key("SharedSummingMergeTree", "a, toDate(b)") == []
    assert key_columns("", ["a"]) == []


def test_counts_that_are_nearly_right_still_mean_unique():
    assert is_unique(100, 100) and not is_unique(99, 100)
    assert is_unique(990_000, 1_000_000)
    assert not is_unique(900_000, 1_000_000)


def test_names_and_texts_are_escaped():
    assert quote("a`b\\c") == "`a\\`b\\\\c`"
    assert literal("it's \\") == "'it\\'s \\\\'"


def test_big_tables_are_sampled_across_all_their_parts():
    table = TableRef(schema_name="d", name="t")
    small = sample_rows_sql(table, ["a"], 100, 10, True)
    assert "ORDER BY rand()" in small and "PREWHERE" not in small
    big = sample_rows_sql(table, ["a"], 10**9, 10, True)
    assert "PREWHERE" in big and big.endswith("ORDER BY rand() LIMIT 10")
    other_engine = sample_rows_sql(table, ["a"], 10**9, 10, False)
    assert other_engine == "SELECT `a` FROM `d`.`t` LIMIT 10"
    column = ColumnRef(table=table, column="a")
    assert "LIMIT 500" in top_values_sql(column, None, False, 500, 5)
    assert "PREWHERE" in top_values_sql(column, 10**9, True, 500, 5)


ALLOWED = [
    "SELECT count() FROM shop.orders FINAL PREWHERE id > 1 WHERE a = 1",
    "SELECT status, countIf(x > 1), quantile(0.9)(y) FROM t GROUP BY status",
    "SELECT * FROM t LIMIT 2 BY id",
    "SELECT arrayJoin(tags) AS tag, count() FROM t GROUP BY tag",
    "SELECT a, x FROM t ARRAY JOIN arr AS x",
    "SELECT arrayMap(x -> x + 1, a) FROM t",
    "SELECT * FROM t ASOF LEFT JOIN u ON t.a = u.a AND t.b >= u.b",
    "SELECT number FROM numbers(10)",
    "WITH 5 AS n SELECT n",
    "SELECT toStartOfMonth(d) AS m, uniq(a) FROM t GROUP BY m WITH TOTALS",
    "SELECT formatDateTime(d, '%Y-%m') FROM t",
    "SELECT dictGet('d', 'name', id) FROM t",
    "SELECT cutURLParameter(link, 'a'), file, url FROM t",
]
REFUSED = [
    "",
    "DROP TABLE t",
    "INSERT INTO t SELECT 1",
    "ALTER TABLE t DELETE WHERE 1",
    "OPTIMIZE TABLE t FINAL",
    "SYSTEM SHUTDOWN",
    "SET readonly = 0",
    "SHOW TABLES",
    "SELECT 1; DROP TABLE t",
    "SELECT * FROM url('http://169.254.169.254/', LineAsString)",
    "SELECT * FROM `url`('http://x', LineAsString)",
    "SELECT * FROM file('/etc/passwd')",
    "SELECT file('/etc/passwd')",
    "SELECT * FROM s3('http://x', CSV)",
    "SELECT * FROM remote('h', d.t)",
    "SELECT * FROM remoteSecure('h', d.t)",
    "SELECT * FROM cluster('c', d.t)",
    "SELECT * FROM mysql('h:1', 'd', 't', 'u', 'p')",
    "SELECT * FROM postgresql('h:1', 'd', 't', 'u', 'p')",
    "SELECT * FROM executable('a.sh', CSV, 'x Int8')",
    "SELECT * FROM merge('d', '.*')",
    "SELECT * FROM brandNewTableFunction('x')",
    "SELECT * FROM a JOIN url('http://x', CSV) AS u ON a.x = u.x",
    "SELECT 1 WHERE 1 IN (SELECT * FROM url('http://x', CSV))",
    "SELECT 1 WHERE 1 IN url('http://x', CSV)",
    "WITH a AS (SELECT * FROM url('http://x', CSV)) SELECT * FROM a",
    "SELECT 1 UNION ALL SELECT * FROM url('http://x', CSV)",
    "SELECT 1 SETTINGS max_execution_time = 0",
    "SELECT * FROM (SELECT 1 SETTINGS readonly = 0)",
    "SELECT 1 FORMAT CSV",
    "SELECT 1 INTO OUTFILE 'x'",
    "SELECT sleepEachRow(3) FROM numbers(100)",
    "SELECT aiGenerateContent('x')",
    "SELECT * FROM {t:Identifier}",
]


@pytest.mark.parametrize("query", ALLOWED)
def test_ordinary_queries_are_allowed(query):
    assert ClickHouseQueryValidator().validate(query + ";") == query


@pytest.mark.parametrize("query", REFUSED)
def test_anything_else_is_refused(query):
    with pytest.raises(UnsafeQueryError):
        ClickHouseQueryValidator().validate(query)


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (
            "HTTPDriver: Code: 60. DB::Exception: Unknown table expression identifier 'nope'"
            + " in scope SELECT 1. (X) (version 25.8.1.1 (official build))",
            "relation nope does not exist",
        ),
        (
            "Code: 60. DB::Exception: Table shop.nope does not exist. (X) (version 24.3)",
            "relation shop.nope does not exist",
        ),
        (
            "Code: 47. DB::Exception: Missing columns: 'nope' while reading. (X)",
            "column nope does not exist",
        ),
        ("Code: 159. DB::Exception: Timeout exceeded", "maximum execution time"),
        ("Code: 516. DB::Exception: ro: Authentication failed", "Login failed"),
    ],
)
def test_server_errors_are_reworded(raw, message):
    text = explain_error(DatabaseError(raw), Address.parse(URL), "sales")
    assert message in text and "(version" not in text
