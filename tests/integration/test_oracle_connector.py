import datetime
import decimal
from concurrent.futures import ThreadPoolExecutor

import pytest

from datalyst.config import Settings
from datalyst.connectors import create_datasource
from datalyst.connectors.oracle import OracleDataSource
from datalyst.core.exceptions import QueryExecutionError
from datalyst.core.models import ColumnRef, TableKind, TableRef
from datalyst.core.rows import CUT
from datalyst.enrichment.pipeline import profile, relationships

pytestmark = pytest.mark.integration


def ref(shop, name: str, schema: str | None = None) -> TableRef:
    return TableRef(schema_name=schema or shop.owner, name=name)


def test_reads_tables_keys_types_and_comments(oracle_source, oracle_shop):
    owner = oracle_shop.owner
    schema = oracle_source.get_schema()

    mine = {
        t.qualified_name
        for t in schema.tables
        if t.schema_name in (owner, oracle_shop.ops)
    }
    assert mine == {
        *(
            f"{owner}.{name}"
            for name in (
                "CUSTOMERS",
                "PRODUCTS",
                "ORDERS",
                "ORDER_ITEMS",
                "VISITS",
                "CUSTOMER_ORDERS",
            )
        ),
        f"{oracle_shop.ops}.Targets",
    }
    assert not any(t.schema_name in ("SYS", "SYSTEM") for t in schema.tables)
    orders = schema.get_table(f"{owner}.ORDERS")
    assert orders.primary_key == ["ID"] and orders.row_estimate == 2000
    assert [
        (fk.column, fk.references_table, fk.references_column)
        for fk in orders.foreign_keys
    ] == [("CUSTOMER_ID", f"{owner}.CUSTOMERS", "ID")]
    view = schema.get_table(f"{owner}.CUSTOMER_ORDERS")
    assert (view.kind, view.row_estimate) == (TableKind.VIEW, None)
    assert view.description == "Orders per customer"

    customers = schema.get_table(f"{owner}.CUSTOMERS")
    columns = {c.name: c for c in customers.columns}
    assert customers.description == "People who have bought something"
    assert columns["COUNTRY"].description == "ISO country code"
    assert columns["NAME"].data_type == "nvarchar2(100)"
    assert columns["CREATED_AT"].data_type == "date"
    assert columns["NAME"].nullable is False
    targets = schema.get_table(f"{oracle_shop.ops}.Targets")
    assert targets.primary_key == ["year", "country"]
    assert targets.columns[3].data_type == "clob" and targets.columns[3].nullable


def test_describes_only_the_tables_asked_for(oracle_source, oracle_shop):
    wanted = [ref(oracle_shop, "ORDERS"), ref(oracle_shop, "Targets", oracle_shop.ops)]
    many = wanted + [ref(oracle_shop, f"MISSING_{i}") for i in range(900)]

    names = {t.name for t in oracle_source.describe_tables(many)}

    assert names == {"ORDERS", "Targets"}
    assert oracle_source.describe_tables([]) == []


def test_one_schema_makes_unqualified_names_work(oracle_shop):
    # Typed in lower case, as people do; Oracle keeps it in upper case.
    with OracleDataSource(
        oracle_shop.url(), include_schemas=[oracle_shop.owner.lower()]
    ) as source:
        assert {t.schema_name for t in source.get_schema().tables} == {
            oracle_shop.owner
        }
        assert source.default_schema == oracle_shop.owner
        assert source.execute("SELECT COUNT(*) FROM orders").rows == [[2000]]


def test_values_keep_their_types(oracle_source, oracle_shop):
    result = oracle_source.execute(
        "SELECT COUNT(*) AS total, MIN(ordered_at) AS first, "
        "CAST(1.5 AS NUMBER(4,2)) AS d, N'ünïcode' AS u, '' AS empty, "
        "12345678901234567890123 AS big, 0.1 AS tenth, "
        "INTERVAL '2' YEAR AS y, TO_BLOB(HEXTORAW('FF')) AS b "
        f"FROM {oracle_shop.owner}.orders"
    )

    assert result.columns[:3] == ["TOTAL", "FIRST", "D"]
    assert result.rows == [
        [
            2000,
            datetime.datetime(2025, 1, 1, 1),
            decimal.Decimal("1.5"),
            "ünïcode",
            None,
            12345678901234567890123,
            decimal.Decimal("0.1"),
            "2 years 0 months",
            b"\xff",
        ]
    ]
    result.model_dump_json()


def test_long_numbers_keep_their_digits(oracle_source, oracle_shop):
    query = (
        "SELECT 12345678901234567.89 AS a, CAST(1.5 AS NUMBER(10, 2)) AS b, 7 AS c "
        "FROM dual"
    )
    [[long, short, whole]] = oracle_source.execute(query).rows
    assert (str(long), float(short), whole) == ("12345678901234567.89", 1.5, 7)


def test_text_dates_compare_the_same_everywhere(oracle_source, oracle_shop):
    count = oracle_source.execute(
        f"SELECT COUNT(*) FROM {oracle_shop.owner}.visits "
        "WHERE visited_at < '2025-03-02'"
    )
    assert count.rows == [[23]]


def test_long_values_are_cut_and_the_order_is_kept(oracle_source, oracle_shop):
    result = oracle_source.execute(
        "SELECT id, XMLTYPE.getClobVal(XMLTYPE('<r>' || TO_CLOB(LPAD('x', 3000, 'x'))"
        " || '</r>')) AS short, TO_CLOB(LPAD('y', 10, 'y')) AS tiny "
        f"FROM {oracle_shop.owner}.orders WHERE id <= 3 ORDER BY id DESC"
    )
    assert [row[0] for row in result.rows] == [3, 2, 1]
    assert all(row[2] == "y" * 10 for row in result.rows)
    assert not result.truncated

    long = oracle_source.execute(
        "SELECT 1 AS id, (SELECT XMLAGG(XMLELEMENT(e, LPAD('x', 3000, 'x')))"
        ".getClobVal() FROM dual CONNECT BY LEVEL <= 200) AS body FROM dual"
    )
    assert long.rows[0][0] == 1 and long.rows[0][1].endswith(CUT)
    assert long.truncated and not long.more_rows


def test_truncates_to_max_rows(oracle_source, oracle_shop):
    result = oracle_source.execute(f"SELECT id FROM {oracle_shop.owner}.orders")

    assert (result.row_count, result.truncated) == (50, True)
    assert oracle_source.execute("SELECT 1 FROM dual").rows == [[1]]


def test_reading_the_catalog_has_a_time_limit_of_its_own(oracle_shop):
    with OracleDataSource(oracle_shop.url(), timeout_seconds=0.5) as source:
        assert source.fingerprints()
        with source._connection.lease() as conn:
            assert conn.call_timeout == 500


def test_a_slow_query_is_stopped(oracle_source):
    with pytest.raises(QueryExecutionError, match="execution time"):
        oracle_source.execute(
            "SELECT COUNT(*) FROM all_objects a, all_objects b, all_objects c"
        )
    assert oracle_source.execute("SELECT 2 FROM dual").rows == [[2]]


def test_errors_are_explained_and_leave_the_connection_usable(
    oracle_source, oracle_shop
):
    for query, message in (
        ("SELECT * FROM nope", "does not exist"),
        (f"SELECT nope FROM {oracle_shop.owner}.orders", 'column "NOPE" does not'),
        ("SELECT 1/0 FROM dual", "divisor is equal to zero"),
    ):
        with pytest.raises(QueryExecutionError, match=message) as caught:
            oracle_source.execute(query)
        assert "docs.oracle.com" not in str(caught.value)
    assert oracle_source.execute("SELECT 3 FROM dual").rows == [[3]]


def test_a_user_who_may_write_still_cannot(oracle_shop):
    """The validator stops writes first; this proves the read-only transaction
    behind it."""
    with OracleDataSource(oracle_shop.url(oracle_shop.owner)) as owner:
        for query in (
            "UPDATE products SET price = 0",
            "BEGIN DELETE FROM visits; COMMIT; END;",
        ):
            with pytest.raises(Exception, match="READ ONLY"):
                owner._reader.read(query)
        assert owner.execute("SELECT COUNT(*) FROM visits").rows == [[300]]
        assert owner.execute("SELECT MIN(price) FROM products").rows[0][0] > 0


def test_check_reports_the_real_reason(oracle_shop):
    good = oracle_shop.url()
    with OracleDataSource(good) as source:
        source.check()
    port = f":{good.rsplit(':', 1)[1].split('/')[0]}/"
    for url, message in (
        (oracle_shop.url(password="nope"), "Login failed"),
        (good.rsplit("/", 1)[0] + "/NO_SUCH_DB", "does not know the database"),
        (good.replace(port, ":1/"), "refused"),
        ("oracle://u:p@no.such.host.invalid/x", "Could not find the server"),
    ):
        with (
            OracleDataSource(url) as source,
            pytest.raises(QueryExecutionError, match=message),
        ):
            source.check()


def test_fingerprints_change_only_for_the_altered_table(oracle_source, oracle_shop):
    def prints():
        return {
            f.table.name: f.fingerprint
            for f in oracle_source.fingerprints()
            if f.table.schema_name == oracle_shop.owner
        }

    before = prints()
    cur = oracle_shop.admin.cursor()
    cur.execute(f"ALTER TABLE {oracle_shop.owner}.products ADD sku VARCHAR2(20)")
    try:
        after = prints()
    finally:
        cur.execute(f"ALTER TABLE {oracle_shop.owner}.products DROP COLUMN sku")

    assert [n for n in before if before[n] != after[n]] == ["PRODUCTS"]
    assert prints() == before


def test_samples_tables_views_and_tables_that_cannot_be_sorted(
    oracle_source, oracle_shop
):
    sample = oracle_source.sample_rows(ref(oracle_shop, "ORDERS"), 25)
    assert sample.columns == ["ID", "CUSTOMER_ID", "STATUS", "ORDERED_AT"]
    assert sample.row_count == 25
    assert [r[0] for r in sample.rows] != sorted(r[0] for r in sample.rows)
    view = oracle_source.sample_rows(ref(oracle_shop, "CUSTOMER_ORDERS"), 5)
    assert view.row_count == 5
    with pytest.raises(QueryExecutionError, match="does not exist"):
        oracle_source.sample_rows(ref(oracle_shop, "NOPE"))

    cur = oracle_shop.admin.cursor()
    cur.execute(f"CREATE TABLE {oracle_shop.owner}.old_notes (id NUMBER, body LONG)")
    try:
        cur.execute(f"INSERT INTO {oracle_shop.owner}.old_notes VALUES (1, 'hello')")
        cur.execute(
            f"GRANT SELECT ON {oracle_shop.owner}.old_notes TO {oracle_shop.reader}"
        )
        old = oracle_source.sample_rows(ref(oracle_shop, "OLD_NOTES"))
        assert old.rows == [[1, "hello"]]
    finally:
        cur.execute(f"DROP TABLE {oracle_shop.owner}.old_notes PURGE")


def test_a_big_table_is_sampled_beyond_its_first_rows(oracle_source, oracle_shop):
    table = f"{oracle_shop.owner}.events"
    cur = oracle_shop.admin.cursor()
    cur.execute(
        f"CREATE TABLE {table} AS SELECT LEVEL AS id, 'event ' || LEVEL AS name "
        "FROM dual CONNECT BY LEVEL <= 300000"
    )
    try:
        cur.callproc("DBMS_STATS.GATHER_TABLE_STATS", [oracle_shop.owner, "EVENTS"])
        cur.execute(f"GRANT SELECT ON {table} TO {oracle_shop.reader}")
        # Each sample reads a random part of the table, and one can be at its start.
        samples = [
            oracle_source.sample_rows(ref(oracle_shop, "EVENTS"), 200) for _ in range(5)
        ]
        assert [sample.row_count for sample in samples] == [200] * 5
        assert max(row[0] for sample in samples for row in sample.rows) > 1000
    finally:
        cur.execute(f"DROP TABLE {table} PURGE")


def test_top_values_and_containment(oracle_source, oracle_shop):
    status = ColumnRef(table=ref(oracle_shop, "ORDERS"), column="STATUS")
    assert {v.value: v.count for v in oracle_source.top_values(status)} == {
        "pending": 500,
        "paid": 500,
        "shipped": 500,
        "cancelled": 500,
    }
    notes = ColumnRef(
        table=ref(oracle_shop, "Targets", oracle_shop.ops), column="Notes"
    )
    assert [v.value for v in oracle_source.top_values(notes)] == ["Stretch goal"]

    child = ColumnRef(table=ref(oracle_shop, "ORDERS"), column="CUSTOMER_ID")
    parent = ColumnRef(table=ref(oracle_shop, "CUSTOMERS"), column="ID")
    assert oracle_source.containment(child, parent).ratio == 1.0
    wrong = ColumnRef(table=ref(oracle_shop, "PRODUCTS"), column="ID")
    assert oracle_source.containment(child, wrong).ratio < 1.0


def test_enrichment_runs_on_oracle(oracle_source, oracle_shop):
    schema = oracle_source.get_schema()
    result = profile(oracle_source, schema.get_table(f"{oracle_shop.owner}.ORDERS"))

    assert result.profiles["STATUS"].top_values
    assert result.profiles["ID"].unique
    assert any(
        r.child.qualified_name == f"{oracle_shop.owner}.VISITS.CUSTOMER_ID"
        and r.parent.qualified_name == f"{oracle_shop.owner}.CUSTOMERS.ID"
        for r in relationships(oracle_source, schema)
    )


def test_registered_and_told_the_version(oracle_shop):
    with create_datasource(oracle_shop.url(), Settings()) as source:
        assert isinstance(source, OracleDataSource)
        assert source.dialect.startswith("Oracle Database ")
        assert source.dialect[-2:] in ("ai", "9c", "8c", "1c", "2c")


def test_parallel_queries_share_the_pool(oracle_shop):
    with (
        OracleDataSource(oracle_shop.url(), pool_max_size=3) as source,
        ThreadPoolExecutor(8) as pool,
    ):
        counts = list(
            pool.map(
                lambda i: source.execute(
                    f"SELECT COUNT(*) FROM {oracle_shop.owner}.orders WHERE id > {i}"
                ).rows[0][0],
                range(24),
            )
        )
    assert counts == [2000 - i for i in range(24)]


def test_a_time_with_a_named_zone_can_be_read(oracle_source):
    result = oracle_source.execute(
        "SELECT TIMESTAMP '2025-07-01 12:00:00 Europe/Berlin' AS t, 1 AS n, "
        "TO_CLOB('long') AS c FROM dual"
    )
    assert result.columns == ["T", "N", "C"]
    assert result.rows == [[datetime.datetime(2025, 7, 1, 12), 1, "long"]]


def test_a_date_before_year_1_gets_a_message(oracle_source):
    with pytest.raises(QueryExecutionError, match="TO_CHAR"):
        oracle_source.execute("SELECT DATE '-0044-03-15' FROM dual")
    old = "SELECT TO_CHAR(DATE '-0044-03-15', 'SYYYY') FROM dual"
    assert oracle_source.execute(old).rows == [["-0044"]]


def test_a_table_with_named_zones_has_samples(oracle_source, oracle_shop):
    owner, cursor = oracle_shop.owner, oracle_shop.admin.cursor()
    cursor.execute(f"CREATE TABLE {owner}.calls (at TIMESTAMP WITH TIME ZONE)")
    try:
        cursor.execute(
            f"INSERT INTO {owner}.calls VALUES "
            "(TIMESTAMP '2025-07-01 12:00:00 Europe/Berlin')"
        )
        oracle_shop.admin.commit()
        cursor.execute(f'GRANT SELECT ON {owner}.calls TO "{oracle_shop.reader}"')
        sample = oracle_source.sample_rows(ref(oracle_shop, "CALLS"), 5)
        assert sample.rows == [[datetime.datetime(2025, 7, 1, 12)]]
    finally:
        cursor.execute(f"DROP TABLE {owner}.calls PURGE")
