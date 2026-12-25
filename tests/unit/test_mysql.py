import pymysql
import pytest

from datalyst.config import Settings
from datalyst.connectors import create_datasource, datasource_kind, supported_schemes
from datalyst.connectors.mysql import MySQLDataSource, MySQLQueryValidator
from datalyst.connectors.mysql.address import Address
from datalyst.connectors.mysql.catalog_sql import tables_filter
from datalyst.connectors.mysql.errors import TIMEOUT_MESSAGE, explain_error
from datalyst.connectors.mysql.introspection import (
    Catalog,
    Relation,
    build_fingerprints,
    build_schema,
    enum_values,
)
from datalyst.connectors.mysql.profiling import quoted_table, sample_rows_sql
from datalyst.connectors.mysql.versions import timeout_sql
from datalyst.core.connection import ConnectionSettings, TlsMode
from datalyst.core.exceptions import ConfigurationError, UnsafeQueryError
from datalyst.core.models import TableKind, TableRef
from datalyst.enrichment.profiler import type_family

UNREADABLE_CA = """-----BEGIN CERTIFICATE-----
AAAA
-----END CERTIFICATE-----"""
validator = MySQLQueryValidator()


@pytest.mark.parametrize(
    "query",
    [
        "SELECT 1",
        "SELECT `id` FROM `shop`.`orders` LIMIT 10;",
        "SELECT c.name, COUNT(*) FROM customers c JOIN orders o ON o.customer_id = c.id GROUP BY 1",
        "WITH t AS (SELECT * FROM orders) SELECT COUNT(*) FROM t",
        "SELECT DATE_FORMAT(ordered_at, '%Y-%m') AS month FROM orders",
        "SELECT STR_TO_DATE(d, '%d/%m/%Y') FROM t",
    ],
)
def test_validator_allows_reads(query):
    assert validator.validate(query)


@pytest.mark.parametrize(
    "query",
    [
        "",
        "DELETE FROM orders",
        "UPDATE orders SET status = 'paid'",
        "INSERT INTO orders VALUES (1)",
        "DROP TABLE orders",
        "TRUNCATE orders",
        "SHOW TABLES",
        "CALL cleanup()",
        "SET GLOBAL read_only = 0",
        "SELECT 1; DROP TABLE orders",
        "SELECT SLEEP(10)",
        "SELECT BENCHMARK(100000000, MD5('x'))",
        "SELECT LOAD_FILE('/etc/passwd')",
        "SELECT GET_LOCK('a', 10)",
        "SELECT * FROM orders INTO OUTFILE '/tmp/orders'",
        "SELECT * FROM orders INTO DUMPFILE '/tmp/orders'",
        "SELECT * FROM orders FOR UPDATE",
        "SELECT * FROM orders LOCK IN SHARE MODE",
        "SELECT * INTO @everything FROM orders",
        "LOAD DATA INFILE '/tmp/x' INTO TABLE orders",
    ],
)
def test_validator_blocks_everything_else(query):
    with pytest.raises(UnsafeQueryError):
        validator.validate(query)


@pytest.mark.parametrize(
    "query",
    [
        # The server runs these; sqlglot drops them, so they must be refused.
        "SELECT 1 /*!50000 , load_file('/etc/passwd') */",
        "SELECT id, name FROM customers /*!50000 UNION SELECT pay, name FROM payroll.salaries */",
        "SELECT id, name FROM customers /*! UNION SELECT pay, name FROM payroll.salaries */",
        "SELECT 1 /*!40001 SQL_NO_CACHE */ FROM orders",
        "SELECT 1 /*!50000INTO OUTFILE '/tmp/x'*/",
        "SELECT 1 /*!, sleep(5) */",
        # MariaDB's own executable comment.
        "SELECT 1 /*M!100000 , load_file('/etc/passwd') */",
        "SELECT /*! * */ FROM orders",
        # Without a space after it, -- is no comment for the server.
        "SELECT 1--1 /*!50000 UNION SELECT pay FROM payroll.salaries */",
        "SELECT 1 --1 /*! UNION SELECT pay FROM payroll.salaries */",
        "SELECT 1 --\x7f '\n/*! UNION SELECT pay FROM payroll.salaries */",
    ],
)
def test_validator_blocks_executable_comments(query):
    with pytest.raises(UnsafeQueryError):
        validator.validate(query)


@pytest.mark.parametrize(
    "query",
    [
        # A /*! inside a string or a plain comment is not an executable comment,
        # just as the server reads it.
        "SELECT '/*!50000 UNION SELECT 1 */' AS note",
        "SELECT `/*!weird`.id FROM `/*!weird`",
        "SELECT 1 /* a normal /*! looking comment */ FROM orders",
        "SELECT 1 -- /*!50000 SELECT */",
        "SELECT 1 # /*!50000 SELECT */",
        "SELECT 1 --\t/*!50000 SELECT */",
        "SELECT 5--2 AS seven FROM orders",
        "SELECT 1 --",
        "SELECT 'it''s /*! ok' AS note FROM orders",
    ],
)
def test_validator_allows_harmless_comment_text(query):
    assert validator.validate(query)


def test_connection_url_is_parsed():
    target = Address.parse("mysql://ro%40corp:p%3Ass@db.internal:3310/shop?ssl=true")

    assert target == Address(
        host="db.internal",
        port=3310,
        user="ro@corp",
        password="p:ss",
        database="shop",
        tls_mode=TlsMode.REQUIRE,
    )
    plain = Address.parse("mysql://u@localhost")
    assert (plain.port, plain.database, plain.password, plain.tls_mode) == (
        3306,
        None,
        None,
        None,
    )


def test_the_database_name_is_decoded():
    assert Address.parse("mysql://u@h/my%20db").database == "my db"


@pytest.mark.parametrize(
    ("query", "tls", "message"),
    [
        ("?ssl-ca=/missing/ca.pem", None, "CA file /missing/ca.pem .ssl-ca. can't be"),
        ("", {"mode": "verify-ca", "ca_cert": UNREADABLE_CA}, "The CA certificate can"),
    ],
)
def test_a_ca_that_cannot_be_read_is_explained(query, tls, message):
    settings = ConnectionSettings(url=f"mysql://u@h/db{query}", tls=tls)
    with pytest.raises(ConfigurationError, match=message):
        MySQLDataSource(settings)


@pytest.mark.parametrize(
    ("query", "mode"),
    [
        ("", None),
        ("ssl=false", TlsMode.DISABLE),
        ("ssl=1", TlsMode.REQUIRE),
        ("ssl-mode=VERIFY_IDENTITY", TlsMode.VERIFY_FULL),
        ("ssl_mode=verify_ca", TlsMode.VERIFY_CA),
        ("sslmode=verify-full", TlsMode.VERIFY_FULL),
        ("ssl-mode=PREFERRED", TlsMode.PREFER),
        ("ssl-ca=/etc/ssl/rds.pem", TlsMode.VERIFY_CA),
    ],
)
def test_tls_mode_is_read_from_the_address(query, mode):
    assert Address.parse(f"mysql://u@h/db?{query}").tls_mode == mode


def test_unknown_tls_mode_is_refused():
    with pytest.raises(ConfigurationError, match="Unknown ssl-mode"):
        Address.parse("mysql://u@h/db?ssl-mode=strict")


def test_mysql_is_registered():
    assert "mysql" in supported_schemes()
    assert datasource_kind("mysql://u@h/db") == "mysql"
    assert datasource_kind("mysql+pymysql://u@h/db") == "mysql"


def test_datasource_knows_its_dialect_and_default_schema():
    source = create_datasource("mysql://u:p@127.0.0.1:1/shop", Settings(), [])
    try:
        assert isinstance(source, MySQLDataSource)
        assert (source.sql_dialect, source.default_schema) == ("mysql", "shop")
        listed = MySQLDataSource("mysql://u@127.0.0.1:1", include_schemas=["a", "b"])
        assert listed.default_schema == "a"
        assert MySQLDataSource("mysql://u@127.0.0.1:1").default_schema == ""
    finally:
        source.close()


@pytest.mark.parametrize(
    ("column_type", "values"),
    [
        ("enum('a','b','c')", ["a", "b", "c"]),
        ("enum('it''s','plain')", ["it's", "plain"]),
        ("set('x','y')", ["x", "y"]),
        ("varchar(20)", []),
        ("int unsigned", []),
        (f"enum({','.join(repr(str(i)) for i in range(40))})", []),
    ],
)
def test_enum_values(column_type, values):
    assert enum_values(column_type) == values


def test_the_filter_limits_schemas_and_tables():
    where, params = tables_filter(["shop"], None)
    assert where == "TABLE_SCHEMA IN (%s)" and params == ["shop"]

    where, params = tables_filter([], [TableRef(schema_name="s", name="t")])
    assert "NOT IN" in where and "(TABLE_SCHEMA, TABLE_NAME) IN ((%s, %s))" in where
    assert params[-2:] == ["s", "t"]


TABLES = [
    {
        "schema_name": "shop",
        "table_name": "orders",
        "table_type": "BASE TABLE",
        "row_estimate": 20,
        "table_comment": "Customer orders",
    },
    {
        "schema_name": "shop",
        "table_name": "v",
        "table_type": "VIEW",
        "row_estimate": None,
        "table_comment": "VIEW",
    },
]
COLUMNS = [
    {
        "schema_name": "shop",
        "table_name": "orders",
        "column_name": "id",
        "column_type": "int",
        "is_nullable": "NO",
        "column_comment": "",
    },
    {
        "schema_name": "shop",
        "table_name": "orders",
        "column_name": "state",
        "column_type": "enum('a','b')",
        "is_nullable": "YES",
        "column_comment": "Order state",
    },
]
CONSTRAINTS = [
    {
        "schema_name": "shop",
        "table_name": "orders",
        "kind": "PRIMARY KEY",
        "column_name": "id",
        "ref_schema": None,
        "ref_table": None,
        "ref_column": None,
    },
    {
        "schema_name": "shop",
        "table_name": "orders",
        "kind": "FOREIGN KEY",
        "column_name": "customer_id",
        "ref_schema": "shop",
        "ref_table": "customers",
        "ref_column": "id",
    },
]


def test_schema_is_built_from_catalog_rows():
    schema = build_schema(Catalog(TABLES, COLUMNS, CONSTRAINTS))

    orders = schema.get_table("shop.orders")
    assert orders.description == "Customer orders"
    assert orders.row_estimate == 20
    assert orders.primary_key == ["id"]
    assert orders.foreign_keys[0].references_table == "shop.customers"
    state = orders.columns[1]
    assert (state.nullable, state.description) == (True, "Order state")
    assert state.sample_values == ["a", "b"]
    assert orders.columns[0].description is None
    view = schema.get_table("shop.v")
    assert (view.kind, view.description) == (TableKind.VIEW, None)


def test_fingerprint_changes_with_columns_comments_and_keys():
    def fingerprint(tables=TABLES, columns=COLUMNS, constraints=CONSTRAINTS):
        return {
            f.table.name: f.fingerprint
            for f in build_fingerprints(Catalog(tables, columns, constraints))
        }

    base = fingerprint()
    assert base == fingerprint()
    assert fingerprint(columns=COLUMNS[:1])["orders"] != base["orders"]
    assert fingerprint(constraints=CONSTRAINTS[:1])["orders"] != base["orders"]
    commented = [{**TABLES[0], "table_comment": "Other"}, TABLES[1]]
    assert fingerprint(tables=commented)["orders"] != base["orders"]
    assert fingerprint(columns=COLUMNS[:1])["v"] == base["v"]


def test_sampling_is_bounded_on_big_tables():
    table = TableRef(schema_name="shop", name="big`one")

    assert quoted_table(table) == "`shop`.`big``one`"
    small, params = sample_rows_sql(table, Relation(TableKind.TABLE, 100), 10)
    assert "ORDER BY RAND()" in small and params == [10]
    big, params = sample_rows_sql(table, Relation(TableKind.TABLE, 10_000_000), 10)
    assert "SELECT * FROM (SELECT * FROM" in big and params == [200, 10]
    view, params = sample_rows_sql(table, Relation(TableKind.VIEW, None), 10)
    assert "RAND" not in view and params == [10]


@pytest.mark.parametrize(
    ("data_type", "family"),
    [
        ("int", "integer"),
        ("bigint unsigned", "integer"),
        ("tinyint(1)", "integer"),
        ("varchar(255)", "text"),
        ("longtext", "text"),
        ("enum('a','b')", "text"),
        ("decimal(10,2)", "decimal"),
        ("double", "decimal"),
        ("datetime", "temporal"),
        ("json", "json"),
        ("blob", "other"),
        ("integer", "integer"),
        ("character varying", "text"),
    ],
)
def test_profiler_understands_mysql_types(data_type, family):
    assert type_family(data_type) == family


@pytest.mark.parametrize(
    ("server", "expected"),
    [
        ("8.4.3", "SET SESSION max_execution_time = 2500"),
        ("9.1.0", "SET SESSION max_execution_time = 2500"),
        ("5.5.5-10.11.9-MariaDB-ubu2204", "SET SESSION max_statement_time = 2.500"),
        ("11.4.14-MariaDB-ubu2404", "SET SESSION max_statement_time = 2.500"),
    ],
)
def test_the_time_limit_uses_each_servers_own_setting(server, expected):
    assert timeout_sql(server, 2500) == expected


@pytest.mark.parametrize("code", [3024, 1969])
def test_timeouts_read_the_same_on_mysql_and_mariadb(code):
    assert (
        explain_error(pymysql.err.OperationalError(code, "server words"))
        == TIMEOUT_MESSAGE
    )
