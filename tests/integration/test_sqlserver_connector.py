import datetime
import decimal
import uuid

import pytest

from datalyst.connectors import create_datasource
from datalyst.connectors.sqlserver import SqlServerDataSource
from datalyst.core.exceptions import QueryExecutionError, UnsafeQueryError
from datalyst.core.models import ColumnRef, TableKind, TableRef
from datalyst.core.rows import CUT, MAX_CELL_CHARS
from datalyst.enrichment.pipeline import profile, relationships
from tests.integration.conftest import sqlserver_connect

pytestmark = pytest.mark.integration

TABLES = {
    "dbo.customers",
    "dbo.products",
    "dbo.orders",
    "dbo.order_items",
    "dbo.visits",
    "dbo.customer_orders",
    "sales ops.targets",
}


def ref(name: str, schema: str = "dbo") -> TableRef:
    return TableRef(schema_name=schema, name=name)


def test_reads_schema_with_keys(sqlserver_source):
    schema = sqlserver_source.get_schema()

    assert {t.qualified_name for t in schema.tables} == TABLES
    orders = schema.get_table("dbo.orders")
    assert orders.primary_key == ["id"]
    assert [
        (fk.column, fk.references_table, fk.references_column)
        for fk in orders.foreign_keys
    ] == [("customer_id", "dbo.customers", "id")]
    items = schema.get_table("dbo.order_items")
    assert {fk.references_table for fk in items.foreign_keys} == {
        "dbo.orders",
        "dbo.products",
    }
    assert schema.get_table("dbo.customer_orders").kind == TableKind.VIEW
    assert schema.get_table("dbo.orders").row_estimate == 2000
    assert schema.get_table("dbo.customer_orders").row_estimate is None


def test_reads_types_comments_and_composite_keys(sqlserver_source):
    schema = sqlserver_source.get_schema()
    customers = schema.get_table("dbo.customers")
    columns = {c.name: c for c in customers.columns}

    assert customers.description == "People who have bought something"
    assert columns["country"].description == "ISO country code"
    assert columns["name"].data_type == "nvarchar(100)"
    assert columns["country"].data_type == "char(2)"
    assert columns["created_at"].data_type == "datetime2(0)"
    assert columns["name"].nullable is False
    assert schema.get_table("dbo.products").columns[3].data_type == "decimal(10,2)"
    assert schema.get_table("dbo.customer_orders").description == "Orders per customer"

    targets = schema.get_table("sales ops.targets")
    assert targets.primary_key == ["year", "country"]
    notes = next(c for c in targets.columns if c.name == "notes")
    assert notes.data_type == "nvarchar(max)" and notes.nullable


def test_describes_only_the_tables_asked_for(sqlserver_source):
    tables = sqlserver_source.describe_tables(
        [ref("orders"), ref("targets", "sales ops")]
    )

    assert [t.qualified_name for t in tables] == ["dbo.orders", "sales ops.targets"]
    assert sqlserver_source.describe_tables([]) == []


def test_many_tables_are_read_in_batches(sqlserver_source):
    # More pairs than one query may take as parameters (2100).
    wanted = [ref("orders")] + [ref(f"missing_{i}") for i in range(1500)]

    assert [t.qualified_name for t in sqlserver_source.describe_tables(wanted)] == [
        "dbo.orders"
    ]


def test_include_schemas_limits_what_is_read(sqlserver_shop):
    with SqlServerDataSource(
        sqlserver_shop["read_only"], include_schemas=["sales ops"]
    ) as source:
        names = {t.qualified_name for t in source.get_schema().tables}

    assert names == {"sales ops.targets"}


def test_executes_select_with_native_types(sqlserver_source):
    result = sqlserver_source.execute(
        "SELECT COUNT(*) AS total, MIN(ordered_at) AS first, "
        "CAST(1.5 AS decimal(4,2)) AS d, N'ünïcode' AS u FROM dbo.orders"
    )

    assert result.columns == ["total", "first", "d", "u"]
    assert result.rows == [
        [2000, datetime.datetime(2025, 1, 1, 1), decimal.Decimal("1.50"), "ünïcode"]
    ]
    assert result.truncated is False


def test_unqualified_names_resolve_to_dbo(sqlserver_source):
    assert sqlserver_source.execute("SELECT COUNT(*) FROM orders").rows == [[2000]]
    assert sqlserver_source.default_schema == "dbo"


def test_long_values_are_cut(sqlserver_source):
    result = sqlserver_source.execute(
        "SELECT 1 AS id, REPLICATE(CAST(N'é' AS nvarchar(max)), 600000) AS body, "
        "(SELECT REPLICATE(CAST('x' AS varchar(max)), 900000) AS a FOR XML PATH('r'),"
        " TYPE) AS doc, 'after' AS last"
    )
    ((one, body, doc, last),) = result.rows
    assert (one, last) == (1, "after")
    assert body == "é" * MAX_CELL_CHARS + CUT
    assert doc.startswith("<r><a>xxx") and doc.endswith(CUT)
    assert result.truncated and not result.more_rows
    assert sqlserver_source.execute("SELECT 2 AS n").rows == [[2]]


def test_truncates_to_max_rows(sqlserver_source):
    result = sqlserver_source.execute("SELECT id FROM dbo.orders ORDER BY id")

    assert result.row_count == 50
    assert result.truncated is True
    assert result.rows[0] == [1]
    # The connection that had more rows waiting is not reused in a broken state.
    assert sqlserver_source.execute("SELECT 1").rows == [[1]]


def test_query_timeout(sqlserver_source):
    with pytest.raises(QueryExecutionError, match="execution time"):
        sqlserver_source.execute("WAITFOR DELAY '00:00:10'")
    # The pool recovers.
    assert sqlserver_source.execute("SELECT 2").rows == [[2]]


def test_query_errors_leave_the_connection_usable(sqlserver_source):
    with pytest.raises(QueryExecutionError, match="Invalid object name"):
        sqlserver_source.execute("SELECT * FROM dbo.nope")
    with pytest.raises(QueryExecutionError, match="Divide by zero"):
        sqlserver_source.execute("SELECT 1 / 0")
    assert sqlserver_source.execute("SELECT 3").rows == [[3]]


def test_writes_are_rolled_back_even_for_a_login_that_can_write(sqlserver_shop):
    """The validator stops writes first; this proves the rollback behind it."""
    with SqlServerDataSource(sqlserver_shop["owner"]) as owner:
        owner.execute("UPDATE dbo.products SET price = 0")
        owner.execute("CREATE TABLE dbo.scratch (id int)")
        assert owner.execute("SELECT MIN(price) FROM dbo.products").rows[0][0] > 0
        assert owner.execute(
            "SELECT COUNT(*) FROM sys.tables WHERE name = 'scratch'"
        ).rows == [[0]]


def test_read_only_login_cannot_write(sqlserver_source):
    with pytest.raises(QueryExecutionError, match="permission was denied"):
        sqlserver_source.execute("DELETE FROM dbo.visits")


def test_validator_blocks_unsafe_queries(sqlserver_source):
    for query in (
        "DELETE FROM dbo.orders",
        "SELECT * INTO dbo.copy FROM dbo.orders",
        "EXEC xp_cmdshell 'dir'",
        "WAITFOR DELAY '00:00:05'",
        "SELECT * FROM OPENROWSET('SQLNCLI', 'Server=x;', 'SELECT 1')",
        "SELECT * FROM OPENQUERY(other, 'SELECT 1')",
        "SELECT * FROM other.db.dbo.orders",
        "SELECT * FROM dbo.orders WITH (TABLOCKX)",
        "SELECT 1; DROP TABLE dbo.orders",
        (
            "MERGE dbo.orders AS t USING dbo.orders AS s ON 1 = 0 WHEN NOT MATCHED "
            "THEN INSERT (customer_id) VALUES (1);"
        ),
    ):
        with pytest.raises(UnsafeQueryError):
            sqlserver_source.validate(query)
    assert (
        sqlserver_source.validate(
            "SELECT TOP (5) [id] FROM [dbo].[orders] WITH (NOLOCK);"
        )
        == "SELECT TOP (5) [id] FROM [dbo].[orders] WITH (NOLOCK)"
    )


def test_check_reports_the_real_reason(sqlserver_shop):
    wrong_password = sqlserver_shop["read_only"].replace("ro1%21@", "nope@")

    with (
        SqlServerDataSource(wrong_password) as source,
        pytest.raises(QueryExecutionError, match="Login failed"),
    ):
        source.check()
    with SqlServerDataSource(sqlserver_shop["read_only"]) as source:
        source.check()


def test_check_reports_an_unknown_database(sqlserver_shop):
    url = sqlserver_shop["read_only"].rsplit("/", 1)[0] + "/no_such_db"
    with (
        SqlServerDataSource(url) as source,
        pytest.raises(QueryExecutionError, match="no_such_db"),
    ):
        source.check()


def test_check_reports_a_closed_port():
    with (
        SqlServerDataSource("sqlserver://u:p@127.0.0.1:1/db") as source,
        pytest.raises(QueryExecutionError, match="refused"),
    ):
        source.check()


def test_fingerprints_change_only_for_the_altered_table(
    sqlserver_source, sqlserver_shop
):
    before = {
        f.table.qualified_name: f.fingerprint for f in sqlserver_source.fingerprints()
    }

    admin = sqlserver_shop["admin"].cursor()
    admin.execute("ALTER TABLE dbo.products ADD sku VARCHAR(20)")
    try:
        after = {
            f.table.qualified_name: f.fingerprint
            for f in sqlserver_source.fingerprints()
        }
    finally:
        admin.execute("ALTER TABLE dbo.products DROP COLUMN sku")

    assert before.keys() == after.keys() == TABLES
    assert [n for n in before if before[n] != after[n]] == ["dbo.products"]
    assert {
        f.table.qualified_name: f.fingerprint for f in sqlserver_source.fingerprints()
    } == before


def test_samples_rows(sqlserver_source):
    sample = sqlserver_source.sample_rows(ref("orders"), 25)
    assert sample.row_count == 25
    assert sample.columns == ["id", "customer_id", "status", "ordered_at"]

    view = sqlserver_source.sample_rows(ref("customer_orders"), 5)
    assert view.row_count == 5
    with pytest.raises(QueryExecutionError, match="does not exist"):
        sqlserver_source.sample_rows(ref("nope"))


def test_top_values_and_containment(sqlserver_source):
    status = ColumnRef(table=ref("orders"), column="status")
    values = sqlserver_source.top_values(status)

    assert {v.value for v in values} == {"pending", "paid", "shipped", "cancelled"}
    assert all(v.count == 500 for v in values)

    child = ColumnRef(table=ref("orders"), column="customer_id")
    parent = ColumnRef(table=ref("customers"), column="id")
    assert sqlserver_source.containment(child, parent).ratio == 1.0
    wrong = ColumnRef(table=ref("products"), column="id")
    assert sqlserver_source.containment(child, wrong).ratio < 1.0


def test_quoted_names_are_profiled(sqlserver_source):
    country = ColumnRef(table=ref("targets", "sales ops"), column="country")
    assert {v.value for v in sqlserver_source.top_values(country)} == {"US", "DE"}
    assert sqlserver_source.sample_rows(ref("targets", "sales ops")).row_count == 3


def test_names_with_a_percent_sign_are_sampled(sqlserver_source, sqlserver_shop):
    admin = sqlserver_shop["admin"].cursor()
    admin.execute("CREATE TABLE [odd %d] ([100%s] nvarchar(10))")
    try:
        admin.execute("INSERT INTO [odd %d] VALUES ('a'), ('b')")
        table = ref("odd %d")
        column = ColumnRef(table=table, column="100%s")

        assert sorted(sqlserver_source.sample_rows(table, 5).rows) == [["a"], ["b"]]
        assert {v.value for v in sqlserver_source.top_values(column)} == {"a", "b"}
        assert sqlserver_source.containment(column, column).ratio == 1.0
    finally:
        admin.execute("DROP TABLE [odd %d]")


def test_enrichment_runs_on_sql_server(sqlserver_source):
    schema = sqlserver_source.get_schema()
    orders = schema.get_table("dbo.orders")

    result = profile(sqlserver_source, orders)

    assert result.profiles["status"].top_values
    assert result.profiles["id"].unique
    inferred = relationships(sqlserver_source, schema)
    assert any(
        r.child.qualified_name == "dbo.visits.customer_id"
        and r.parent.qualified_name == "dbo.customers.id"
        for r in inferred
    )


def test_the_model_is_told_the_product_and_version(sqlserver_source):
    assert sqlserver_source.dialect.startswith("SQL Server 20")
    assert sqlserver_source.row_limit_syntax == "TOP (n)"


def test_registered_under_both_schemes(sqlserver_shop):
    from datalyst.config import Settings

    for scheme in ("sqlserver", "mssql"):
        url = sqlserver_shop["read_only"].replace("sqlserver://", f"{scheme}://")
        with create_datasource(url, Settings()) as source:
            assert isinstance(source, SqlServerDataSource)
            assert source.execute("SELECT 1").rows == [[1]]


def test_parallel_queries_share_the_pool(sqlserver_shop):
    from concurrent.futures import ThreadPoolExecutor

    with (
        SqlServerDataSource(sqlserver_shop["read_only"], pool_max_size=3) as source,
        ThreadPoolExecutor(8) as pool,
    ):
        counts = list(
            pool.map(
                lambda i: source.execute(
                    f"SELECT COUNT(*) FROM dbo.orders WHERE id > {i}"
                ).rows[0][0],
                range(24),
            )
        )
    assert counts == [2000 - i for i in range(24)]


def test_tables_are_found_when_the_catalog_has_another_collation(
    sqlserver_admin_url,
):
    # A contained database's names have the catalog's collation, not its own.
    with sqlserver_connect(sqlserver_admin_url) as admin:
        cur = admin.cursor()
        cur.execute(
            "SELECT CAST(value_in_use AS int) FROM sys.configurations "
            "WHERE name = 'contained database authentication'"
        )
        was = cur.fetchone()[0]
        cur.execute(
            "EXEC sp_configure 'contained database authentication', 1; RECONFIGURE"
        )
        name = f"datalyst_contained_{uuid.uuid4().hex[:8]}"
        cur.execute(
            f"CREATE DATABASE {name} CONTAINMENT = PARTIAL COLLATE Turkish_CI_AS"
        )
        try:
            with sqlserver_connect(sqlserver_admin_url, name) as owner:
                owner.cursor().execute(
                    "CREATE TABLE dbo.[we]]ird name] (id int PRIMARY KEY)"
                )
            with SqlServerDataSource(f"{sqlserver_admin_url}/{name}") as source:
                [table] = source.describe_tables([ref("we]ird name"), ref("missing")])
                assert table.name == "we]ird name"
                assert source.sample_rows(ref("we]ird name")).rows == []
        finally:
            cur.execute(
                f"ALTER DATABASE {name} SET SINGLE_USER WITH ROLLBACK IMMEDIATE"
            )
            cur.execute(f"DROP DATABASE {name}")
            cur.execute(
                f"EXEC sp_configure 'contained database authentication', {was}; RECONFIGURE"
            )


def test_the_notes_about_wrong_numbers_are_true(sqlserver_source):
    two_hours = "'2026-01-01 23:00', '2026-01-02 01:00'"
    days = sqlserver_source.execute(
        f"SELECT DATEDIFF(day, {two_hours}), DATEDIFF_BIG(second, {two_hours}) / 86400.0"
    )
    assert [round(float(value), 4) for value in days.rows[0]] == [1, 0.0833]

    numbers = "(VALUES (1), (2), (2), (9)) AS numbers(value)"
    averages = sqlserver_source.execute(
        f"SELECT AVG(value), AVG(1.0 * value) FROM {numbers}"
    )
    assert [float(value) for value in averages.rows[0]] == [3, 3.5]
    median = sqlserver_source.execute(
        "SELECT DISTINCT PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY value) OVER () "
        f"AS median FROM {numbers}"
    )
    assert median.rows == [[2]]
