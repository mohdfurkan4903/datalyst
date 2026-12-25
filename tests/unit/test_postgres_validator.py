import pytest

from datalyst.catalog.query_tables import referenced_tables
from datalyst.connectors.clickhouse import ClickHouseQueryValidator
from datalyst.connectors.oracle import OracleQueryValidator
from datalyst.connectors.postgres import PostgresQueryValidator
from datalyst.connectors.sqlserver import SqlServerQueryValidator
from datalyst.core.exceptions import UnsafeQueryError

validator = PostgresQueryValidator()


@pytest.mark.parametrize(
    "query",
    [
        "SELECT 1",
        "select * from public.orders limit 10",
        "SELECT * FROM orders;",
        "  SELECT count(*) FROM orders ;  ",
        (
            "SELECT c.name, count(o.id) FROM customers c "
            "JOIN orders o ON o.customer_id = c.id GROUP BY c.name ORDER BY 2 DESC"
        ),
        (
            "WITH recent AS (SELECT * FROM orders WHERE ordered_at > now() - interval '30 days') "
            "SELECT count(*) FROM recent"
        ),
        "SELECT id FROM orders UNION SELECT id FROM customers",
        "SELECT id FROM orders INTERSECT SELECT customer_id FROM orders",
        "SELECT id FROM orders EXCEPT SELECT customer_id FROM orders",
        "(SELECT 1)",
        "SELECT * FROM (SELECT * FROM orders) AS sub",
        "SELECT id, rank() OVER (PARTITION BY customer_id ORDER BY ordered_at) FROM orders",
        "SELECT lower(name), date_trunc('month', created_at) FROM customers",
        "SELECT 'DELETE FROM orders' AS text",
        "SELECT 1 -- DROP TABLE orders",
        "SELECT /* ; DELETE FROM orders */ 1",
    ],
)
def test_allows_read_only_queries(query):
    assert validator.validate(query) == query.strip().rstrip(";").strip()


@pytest.mark.parametrize(
    "query",
    [
        r"""SELECT u&"\0070g_sleep"(3) FROM (SELECT 1 AS u) t""",
        r"""SELECT U&"\0070g_sleep"(3)""",
        r"""SELECT/**/U&"\0070g_sleep"(3)""",
        r"""SELECT U&"!0070g_sleep" UESCAPE '!' (3)""",
        r"""SELECT t.u&"\0070assword" FROM t""",
        r'''SELECT * FROM U&"\0070g_shadow"''',
        r'''SELECT 1u&"\0070g_sleep"''',
        """SELECT U&"pg_sleep"(3)""",
    ],
)
def test_refuses_names_written_with_character_codes(query):
    with pytest.raises(UnsafeQueryError):
        validator.validate(query)


@pytest.mark.parametrize(
    "query",
    [
        """SELECT u & "b" FROM t""",
        """SELECT menu&"b" FROM t""",
        """SELECT 'u&"b"' AS text""",
        '''SELECT 1 -- u&"b"''',
    ],
)
def test_allows_an_ampersand_that_escapes_nothing(query):
    assert validator.validate(query) == query


@pytest.mark.parametrize(
    "query",
    [
        "INSERT INTO orders (id) VALUES (1)",
        "UPDATE orders SET status = 'paid'",
        "DELETE FROM orders",
        "DROP TABLE orders",
        "TRUNCATE orders",
        "ALTER TABLE orders ADD COLUMN x int",
        "CREATE TABLE x (id int)",
        "MERGE INTO orders o USING customers c ON o.id = c.id WHEN MATCHED THEN DELETE",
        "GRANT SELECT ON orders TO public",
        "COPY orders TO '/tmp/orders.csv'",
        "SET statement_timeout = 0",
        "BEGIN",
        "COMMIT",
        "VACUUM",
        "SHOW search_path",
        "EXPLAIN ANALYZE DELETE FROM orders",
        "SELECT 1; DROP TABLE orders",
        "SELECT 1; SELECT 2",
        "SELECT * INTO backup FROM orders",
        "SELECT * FROM orders FOR UPDATE",
        "WITH gone AS (DELETE FROM orders RETURNING *) SELECT * FROM gone",
        "SELECT pg_sleep(10)",
        "SELECT PG_SLEEP(10)",
        "SELECT set_config('statement_timeout', '0', false)",
        "SELECT pg_terminate_backend(123)",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT nextval('orders_id_seq')",
        "SELECT * FROM dblink('host=evil', 'SELECT 1') AS t(x int)",
        "SELECT query_to_xml('SELECT usename FROM pg_user', true, true, '')",
        "SELECT table_to_xml('pg_catalog.pg_roles', true, true, '')",
        "SELECT cursor_to_xml('c', 1, true, true, '')",
        "SELECT pg_catalog.pg_notify('channel', 'hello')",
        "SELECT pg_ls_dir('.')",
        "SELECT lo_get(1234)",
        "SELECT lo_import('/etc/passwd')",
        "SELECT dblink_exec('host=evil', 'DROP TABLE x')",
        "SELECT current_setting('data_directory')",
        "SELECT txid_current()",
        "SELECT inet_server_addr()",
        "SELECT * FROM orders WHERE id = (SELECT pg_sleep(5))::text::int",
        "",
        "   ;  ",
        "this is not sql",
    ],
)
def test_blocks_unsafe_queries(query):
    with pytest.raises(UnsafeQueryError):
        validator.validate(query)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT pg_typeof(amount) FROM orders",
        "SELECT pg_size_pretty(1024)",
        "SELECT xmlelement(name total, 1)",
        "SELECT lower(lot_code) FROM orders",
    ],
)
def test_allows_harmless_functions(query):
    assert validator.validate(query)


@pytest.mark.parametrize(
    "query",
    [
        "' OR 1=1 --",
        "SELECT 'abc FROM orders",
        "SELECT 1 /* never closed",
        'SELECT "id FROM orders',
        "Sure! I'd love to help, could you tell me more?",
        "SELECT " + "(" * 5000 + "1" + ")" * 5000,
    ],
)
@pytest.mark.parametrize(
    "check",
    [
        validator,
        ClickHouseQueryValidator(),
        OracleQueryValidator(),
        SqlServerQueryValidator(),
    ],
    ids=["postgres", "clickhouse", "oracle", "sqlserver"],
)
def test_text_that_is_not_a_query_is_refused_not_a_crash(check, query):
    with pytest.raises(UnsafeQueryError):
        check.validate(query)
    assert referenced_tables(query) == []


# Reaching a table outside the source by hiding its name where the scope check
# (which only sees directly-named tables) cannot find it.
CROSS_SOURCE_BYPASSES = {
    "postgres": [
        "SELECT * FROM crosstab('SELECT 1, name, name FROM secret.salaries') AS t(a int, b text)",
        "SELECT * FROM crosstab4('SELECT 1 FROM secret.salaries') AS t(a int)",
        "SELECT * FROM connectby('secret.salaries','name','name','x',0) AS t(a text,b text,c int)",
        "SELECT * FROM ts_stat('SELECT to_tsvector(name) FROM secret.salaries')",
        "SELECT ts_rewrite('a'::tsquery, 'SELECT to_tsquery(name) FROM secret.salaries')",
        "SELECT * FROM pg_shadow",
        "SELECT a.* FROM pg_shadow a, (WITH pg_shadow AS (SELECT 1 x) SELECT x FROM pg_shadow) t",
        "SELECT * FROM pg_catalog.pg_authid",
        "SELECT * FROM information_schema.tables",
    ],
    "sqlserver": [
        "SELECT * FROM otherdb.dbo.customers",
        "SELECT * FROM otherdb..customers",
        "SELECT * FROM [otherdb].[dbo].[customers]",
        "SELECT c.name FROM customers s JOIN otherdb.dbo.customers c ON 1 = 1",
        "SELECT * FROM sys.sql_logins",
        "SELECT * FROM sys.fn_dblog(NULL, NULL)",
        "SELECT * FROM fn_dblog(NULL, NULL)",
        "SELECT * FROM sys.dm_os_enumerate_filesystem('/', '*')",
        "SELECT * FROM sys.dm_os_file_exists('/etc/passwd')",
    ],
    "clickhouse": [
        "SELECT joinGet('other.j', 'name', toInt32(1))",
        "SELECT joinGetOrNull('other.j', 'name', toInt32(1))",
        "SELECT hasColumnInTable('other', 'salaries', 'pay')",
    ],
    "oracle": [
        (
            "SELECT x.n FROM XMLTABLE('fn:collection(\"oradb:/OTHER/SALARIES\")/ROW' "
            "COLUMNS n varchar2(50) PATH 'NAME') x"
        ),
        "SELECT xmlquery('fn:collection(\"oradb:/OTHER/SALARIES\")' RETURNING CONTENT) FROM dual",
    ],
}

_VALIDATORS = {
    "postgres": validator,
    "sqlserver": SqlServerQueryValidator(),
    "clickhouse": ClickHouseQueryValidator(),
    "oracle": OracleQueryValidator(),
}


@pytest.mark.parametrize(
    ("engine", "query"),
    [(engine, q) for engine, qs in CROSS_SOURCE_BYPASSES.items() for q in qs],
)
def test_blocks_reaching_outside_the_source(engine, query):
    with pytest.raises(UnsafeQueryError):
        _VALIDATORS[engine].validate(query)


@pytest.mark.parametrize(
    ("engine", "query"),
    [
        # Look-alikes that are legitimate and must still be allowed.
        ("postgres", "SELECT '/*! crosstab */' AS note, pg_typeof(1)"),
        ("postgres", "SELECT name AS pg_x FROM orders"),
        (
            "postgres",
            "WITH recent AS (SELECT * FROM orders) SELECT count(*) FROM recent",
        ),
        ("sqlserver", "SELECT dbo.customers.name FROM dbo.customers"),
        ("sqlserver", "SELECT * FROM customers c WITH (NOLOCK)"),
        ("clickhouse", "SELECT dictionary_name FROM orders"),
        ("oracle", "SELECT 'oradb is a word' AS note FROM orders"),
    ],
)
def test_allows_similar_but_safe_queries(engine, query):
    assert _VALIDATORS[engine].validate(query)
