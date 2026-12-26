import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import duckdb
import pytest

from datalyst.config import Settings
from datalyst.connectors import create_datasource, datasource_kind
from datalyst.connectors.files import (
    FilesDataSource,
    FilesQueryValidator,
    FileStore,
    LockedFilesDataSource,
)
from datalyst.connectors.files.csv_files import csv_importer
from datalyst.connectors.files.csv_files.csv_importer import import_csv
from datalyst.connectors.files.importer import import_file
from datalyst.connectors.files.names import column_names, table_name
from datalyst.core.exceptions import (
    ConfigurationError,
    NotFoundError,
    QueryExecutionError,
    UnsafeQueryError,
)
from datalyst.core.models import ColumnRef, TableRef
from datalyst.core.rows import CUT, MAX_CELL_CHARS

ORDERS = """\
Order ID,Customer,Order Date,Total ($),Status
1,Ann,2024-01-05,10.50,paid
2,Bob,2024-02-11,20.00,shipped
3,Ann,2024-03-01,7.25,paid
"""
CUSTOMERS = "id,name,country\n1,Ann,US\n2,Bob,DE\n"


@pytest.fixture
def store(tmp_path):
    return FileStore.create(tmp_path / "files")


def upload(tmp_path, store, text, filename, encoding="utf-8"):
    path = tmp_path / "incoming.csv"
    path.write_bytes(text.encode(encoding))
    return store.add(path, filename)


@pytest.fixture
def source(tmp_path, store):
    upload(tmp_path, store, ORDERS, "Orders.csv")
    upload(tmp_path, store, CUSTOMERS, "customers.csv")
    with FilesDataSource(store.url, tmp_path / "files", max_rows=50) as source:
        yield source


@pytest.mark.parametrize(
    ("filename", "table"),
    [
        ("Orders.csv", "orders"),
        ("Q1 Sales (final).csv", "q1_sales_final"),
        ("2024-data.csv", "t_2024_data"),
        ("---.csv", "table"),
    ],
)
def test_table_names(filename, table):
    assert table_name(filename) == table


def test_column_names_are_clean_and_unique():
    assert column_names(
        ["Order ID", "Total ($)", "total", "total", "", "2nd", "ID"]
    ) == [
        "order_id",
        "total",
        "total_2",
        "total_3",
        "column_5",
        "c_2nd",
        "id",
    ]


def test_csv_becomes_a_typed_table(tmp_path, store):
    imported = upload(tmp_path, store, ORDERS, "orders.csv")

    assert imported[0].name == "orders"
    assert imported[0].rows == 3
    assert imported[0].columns == [
        "order_id",
        "customer",
        "order_date",
        "total",
        "status",
    ]
    assert imported[0].replaced is False
    assert upload(tmp_path, store, ORDERS, "orders.csv")[0].replaced is True


def test_schema_is_read_from_the_files(source):
    schema = source.get_schema()

    assert [t.qualified_name for t in schema.tables] == [
        "main.customers",
        "main.orders",
    ]
    orders = schema.get_table("main.orders")
    assert orders.row_estimate == 3
    assert {c.name: c.data_type for c in orders.columns} == {
        "order_id": "BIGINT",
        "customer": "VARCHAR",
        "order_date": "DATE",
        "total": "DOUBLE",
        "status": "VARCHAR",
    }


def test_runs_queries(source):
    result = source.execute(
        "SELECT customer, SUM(total) AS spent FROM main.orders GROUP BY 1 ORDER BY 1"
    )

    assert result.columns == ["customer", "spent"]
    assert result.rows == [["Ann", 17.75], ["Bob", 20.0]]
    assert source.execute("SELECT order_date FROM orders LIMIT 1").rows == [
        [date(2024, 1, 5)]
    ]


def test_semicolon_and_other_delimiters(tmp_path, store):
    imported = upload(tmp_path, store, "a;b\n1;x\n2;y\n", "semi.csv")
    tabs = upload(tmp_path, store, "a\tb\n1\tx\n", "tabs.tsv")

    assert imported[0].columns == ["a", "b"]
    assert tabs[0].columns == ["a", "b"]


def test_older_encodings_are_read(tmp_path, store):
    upload(tmp_path, store, "city,n\nMünchen,1\nZürich,2\n", "cities.csv", "latin-1")
    with FilesDataSource(store.url, store.directory.parent) as source:
        assert source.execute("SELECT city FROM cities ORDER BY 1").rows == [
            ["München"],
            ["Zürich"],
        ]


def test_messy_files_still_import_as_text(tmp_path, store):
    # Numbers for longer than the type guess looks at, then a word.
    messy = "id,value\n" + "4,40\n" * 25000 + "5,n/a\n"
    imported = upload(tmp_path, store, messy, "messy.csv")

    assert imported[0].rows == 25001
    with FilesDataSource(store.url, store.directory.parent) as source:
        assert source.execute("SELECT COUNT(*) FROM messy").rows == [[25001]]
        assert source.execute("SELECT MAX(value) FROM messy").rows == [["n/a"]]


@pytest.mark.parametrize(
    ("content", "filename", "message"),
    [
        ("id,name\n", "empty.csv", "no data rows"),
        ("", "blank.csv", "no data rows"),
        ("a,b\n1,2\n", "notes.pdf", "have to be checked"),
        ("a,b\n1,2\n", "old.xls", "old Excel format"),
        ("a,b\n1,2\n", "noext", "Cannot read"),
    ],
)
def test_bad_uploads_are_rejected(tmp_path, store, content, filename, message):
    with pytest.raises(ConfigurationError, match=message):
        upload(tmp_path, store, content, filename)
    assert store.files() == []
    assert [p.name for p in store.directory.iterdir()] == []


def test_new_and_replaced_files_are_picked_up_without_a_restart(
    tmp_path, store, source
):
    before = {f.table.name: f.fingerprint for f in source.fingerprints()}
    upload(tmp_path, store, "id,sku\n1,a\n", "products.csv")
    time.sleep(0.01)
    upload(tmp_path, store, CUSTOMERS + "3,Cy,FR\n", "customers.csv")

    after = {f.table.name: f.fingerprint for f in source.fingerprints()}
    assert set(after) == {"customers", "orders", "products"}
    assert after["customers"] != before["customers"]
    assert after["orders"] == before["orders"]
    assert source.execute("SELECT COUNT(*) FROM customers").rows == [[3]]

    store.remove("products")
    assert "products" not in {t.name for t in source.describe_tables()}
    with pytest.raises(QueryExecutionError):
        source.execute("SELECT * FROM products")


def test_describes_only_the_tables_asked_for(source):
    tables = source.describe_tables([TableRef(schema_name="main", name="orders")])

    assert [t.name for t in tables] == ["orders"]
    assert source.describe_tables([]) == []


def test_profiling_queries(source):
    orders = TableRef(schema_name="main", name="orders")
    customers = TableRef(schema_name="main", name="customers")

    sample = source.sample_rows(orders, 2)
    assert sample.row_count == 2
    assert sample.columns[0] == "order_id"
    values = source.top_values(ColumnRef(table=orders, column="status"))
    assert [(v.value, v.count) for v in values] == [("paid", 2), ("shipped", 1)]
    joined = source.containment(
        ColumnRef(table=orders, column="customer"),
        ColumnRef(table=customers, column="name"),
    )
    assert joined.ratio == 1.0
    assert source.column_stats(orders) == []


def test_results_are_capped(tmp_path, store):
    upload(
        tmp_path,
        store,
        "n\n" + "\n".join(str(i) for i in range(200)) + "\n",
        "nums.csv",
    )
    with FilesDataSource(store.url, store.directory.parent, max_rows=10) as source:
        result = source.execute("SELECT n FROM nums")

    assert result.row_count == 10 and result.truncated and result.more_rows


def test_long_values_are_cut_and_the_order_is_kept(tmp_path, store):
    upload(tmp_path, store, "n\n3\n1\n2\n", "nums.csv")
    with FilesDataSource(store.url, store.directory.parent, max_rows=10) as source:
        result = source.execute(
            "SELECT n, repeat('é', 300000) AS long, list_value(n) AS list "
            "FROM nums ORDER BY n DESC -- largest first"
        )
        same_name = source.execute("SELECT n, n, 'a' AS n FROM nums LIMIT 1")

    assert result.columns == ["n", "long", "list"]
    assert [(row[0], row[2]) for row in result.rows] == [(3, [3]), (2, [2]), (1, [1])]
    assert all(row[1] == "é" * MAX_CELL_CHARS + CUT for row in result.rows)
    assert result.truncated and not result.more_rows
    assert same_name.columns == ["n", "n", "n"] and same_name.rows == [[3, 3, "a"]]


def test_long_queries_are_stopped(tmp_path, store):
    upload(tmp_path, store, "n\n1\n", "one.csv")
    with FilesDataSource(
        store.url, store.directory.parent, timeout_seconds=0.5
    ) as source:
        with pytest.raises(QueryExecutionError, match="stopped"):
            source.execute(
                "SELECT SUM(a.range * b.range) FROM range(100000) a, range(100000) b"
            )
        assert source.execute("SELECT 1").rows == [[1]]


@pytest.mark.parametrize(
    "query",
    [
        "SELECT * FROM read_csv('/etc/passwd')",
        "SELECT * FROM read_parquet('/tmp/x.parquet')",
        "SELECT * FROM read_text('/etc/passwd')",
        "SELECT * FROM glob('/*')",
        "SELECT * FROM '/etc/passwd'",
        "SELECT * FROM duckdb_settings()",
        "SELECT getenv('HOME')",
        "COPY orders TO '/tmp/out.csv'",
        "ATTACH '/tmp/x.db'",
        "INSTALL httpfs",
        "SET enable_external_access = true",
        "PRAGMA database_list",
        "DELETE FROM orders",
        "DROP VIEW orders",
        "SELECT 1; SELECT 2",
    ],
)
def test_nothing_but_the_uploaded_tables_can_be_read(source, query):
    with pytest.raises(UnsafeQueryError):
        source.validate(query)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT * FROM read_csv('/etc/passwd')",
        "SELECT * FROM read_text('/etc/hosts')",
        "SELECT * FROM glob('/*')",
        "SELECT * FROM '/etc/hosts'",
        "COPY orders TO '/tmp/datalyst_out.csv'",
        "ATTACH '/tmp/datalyst.db'",
        "SET enable_external_access = true",
        "INSTALL httpfs",
    ],
)
def test_duckdb_itself_is_locked_down_when_the_validator_is_bypassed(source, query):
    with pytest.raises(QueryExecutionError):
        source.execute(query)


def test_validator_allows_ordinary_analysis():
    validator = FilesQueryValidator()

    for query in (
        "SELECT * FROM main.orders",
        "SELECT strftime(order_date, '%Y-%m') AS m, COUNT(*) FROM orders GROUP BY 1",
        "SELECT * FROM generate_series(1, 3)",
        "WITH t AS (SELECT * FROM orders) SELECT COUNT(*) FROM t",
        "FROM orders SELECT customer",
    ):
        assert validator.validate(query)


def test_folder_must_be_an_uploaded_source(tmp_path):
    for url in ("files://..", "files://../../etc", "files://sales", "files://"):
        with pytest.raises(ConfigurationError):
            FilesDataSource(url, tmp_path)
        with pytest.raises(ConfigurationError):
            FileStore.from_url(tmp_path, url)
    with pytest.raises(ConfigurationError):
        FileStore.from_url(tmp_path, "postgresql://x/y")


def test_store_lists_removes_and_destroys(tmp_path, store):
    upload(tmp_path, store, CUSTOMERS, "customers.csv")

    assert [(f.table, f.size_bytes > 0) for f in store.files()] == [("customers", True)]
    with pytest.raises(NotFoundError):
        store.remove("nope")
    with pytest.raises(NotFoundError):
        store.remove("../customers")
    store.remove("customers")
    assert store.files() == []
    store.destroy()
    assert not store.directory.exists()


def test_registered_as_a_connector(tmp_path, store):
    assert datasource_kind(store.url) == "files"
    with create_datasource(
        store.url, Settings(files_dir=str(tmp_path / "files"))
    ) as source:
        assert isinstance(source, LockedFilesDataSource)
        assert (source.sql_dialect, source.default_schema) == ("duckdb", "main")
        source.check()
    with (
        create_datasource(
            f"files://{'0' * 32}", Settings(files_dir=str(tmp_path / "files"))
        ) as missing,
        pytest.raises(QueryExecutionError, match="missing"),
    ):
        missing.check()


def test_the_same_file_sent_twice_at_once(tmp_path):
    source = tmp_path / "sales.csv"
    source.write_text("a,b\n" + "1,2\n" * 20000)
    directory = tmp_path / "store"
    with ThreadPoolExecutor(8) as pool:
        done = list(
            pool.map(
                lambda _: import_file(source, "sales.csv", directory)[0], range(16)
            )
        )
    assert {t.rows for t in done} == {20000}
    assert [p.name for p in directory.iterdir()] == ["sales.parquet"]


def read(tmp_path, content, name="data.csv"):
    path = tmp_path / "incoming"
    path.write_bytes(content)
    table = import_file(path, name, tmp_path / "store")[0]
    rows = duckdb.sql(f"FROM '{tmp_path}/store/{table.name}.parquet'").fetchall()
    return table.columns, rows


@pytest.mark.parametrize(
    ("content", "columns", "rows"),
    [
        # One value too many or too few: still columns, and nothing is lost.
        (
            b"a,b\n1,2,3\n4\n5,6\n",
            ["a", "b", "column2"],
            [(1, 2, 3), (4, None, None), (5, 6, None)],
        ),
        (b"note\nhello, world\nbye\n", ["note"], [("hello, world",), ("bye",)]),
        ("नाम,b\nक,2\n".encode("utf-16"), ["नाम", "b"], [("क", 2)]),
        ("café,b\n5 €,2\n".encode("cp1252"), ["cafe", "b"], [(5.0, 2)]),
        (b"a;b\n1,5;x\n3,25;y\n", ["a", "b"], [(1.5, "x"), (3.25, "y")]),
        (b"a;b\n1.5;x\n3.25;y\n", ["a", "b"], [(1.5, "x"), (3.25, "y")]),
    ],
)
def test_csv_files_as_programs_really_write_them(tmp_path, content, columns, rows):
    assert read(tmp_path, content) == (columns, rows)


@pytest.mark.parametrize("content", [b"", b"\n\n\n", b"   \n  \n", b"a,b\n"])
def test_a_file_without_data_is_refused(tmp_path, content):
    with pytest.raises(ConfigurationError, match="no data rows"):
        read(tmp_path, content)


def test_a_file_that_is_not_text_is_refused(tmp_path):
    with pytest.raises(ConfigurationError, match="not a text file"):
        read(tmp_path, bytes(range(256)) * 20)


def test_files_named_in_other_scripts_do_not_replace_each_other():
    names = [table_name(n) for n in ("ग्राहक.csv", "名前.csv", "Größe 1.csv")]
    assert names == ["ग्राहक", "名前", "große_1"]
    assert len(table_name("名" * 250 + ".csv").encode()) < 200


GOOD_ROWS = "".join(f"p{i},{i},Oslo\n" for i in range(20))


def imported(tmp_path, text):
    source = tmp_path / "data.csv"
    source.write_text(text, encoding="utf-8")
    (table,) = import_file(source, "data.csv", tmp_path / "out")
    found = duckdb.sql(f"SELECT * FROM '{tmp_path}/out/data.parquet'")
    return table, dict(zip(found.columns, map(str, found.types), strict=True)), found


@pytest.mark.parametrize(
    ("text", "rows", "where"),
    [
        (f"name,qty,city\n{GOOD_ROWS}p20,5,Oslo,extra\n", 21, "row 21"),
        (f"name,qty,city\np,1,a,b\n{GOOD_ROWS}", 21, "row 1"),
        (f"name,qty,city\n{GOOD_ROWS}Smith, John,5,Oslo\n{GOOD_ROWS}", 41, "row 21"),
        ("a,b\n1,2\n3\n4,5,6\n", 3, "row 3"),
    ],
)
def test_one_longer_row_does_not_cost_the_others(tmp_path, text, rows, where):
    table, types, _ = imported(tmp_path, text)
    assert table.rows == rows
    assert next(iter(types)) in ("name", "a")
    (note,) = table.notes
    assert note.startswith("1 row has more values") and where in note


# DuckDB guesses a file's layout from fewer rows than this.
MANY_ROWS = "id,name,amount\n" + "".join(f"{i},n{i},{i * 2}\n" for i in range(25_000))


@pytest.mark.parametrize(
    ("last_rows", "expected"),
    [
        ('1,"Smith, John",5\n', (1, "Smith, John", 5)),
        ('1,"two\nlines",5\n', (1, "two\nlines", 5)),
        ("1,x\n", (1, "x", None)),
        ("1,x,n/a\n", (1, "x", "n/a")),
        ("1,x,5,more,again\n", (1, "x", 5, "more", "again")),
        ('0,"y, z",7,more\n1,x\n', (1, "x", None, None)),
    ],
)
def test_a_surprise_far_down_is_read_like_one_at_the_top(tmp_path, last_rows, expected):
    table, types, found = imported(tmp_path, MANY_ROWS + last_rows)
    assert table.rows == 25_000 + last_rows.count("\n") - last_rows.count("two")
    assert types["id"] == "BIGINT"
    assert found.fetchall()[-1] == expected
    assert len(table.notes) == ("more" in last_rows)


@pytest.mark.parametrize("extra", ["", ",d,e"])
def test_uneven_rows_can_have_line_breaks_in_quotes(tmp_path, extra):
    text = f'id,name,note\n1,a,"x\ny"\n2,b\n3,c,z{extra}\n'
    table, types, found = imported(tmp_path, text)
    rows = [row[:3] for row in found.fetchall()]
    assert rows == [(1, "a", "x\ny"), (2, "b", None), (3, "c", "z")]
    assert len(types) == (5 if extra else 3) and len(table.notes) == bool(extra)


def test_lines_above_the_table_are_still_left_out(tmp_path):
    text = f"My report\nPeriod: Jan, 2026\n\nname,qty,city\n{GOOD_ROWS}"
    table, types, _ = imported(tmp_path, text)
    assert (table.rows, list(types), table.notes) == (20, ["name", "qty", "city"], [])


@pytest.mark.parametrize(
    ("values", "read_as"),
    [
        (["1E5", "2E10", "77"], ["1E5", "2E10", "77"]),
        (["001E5", "2e3", ""], ["001E5", "2e3", None]),
        (["1E400", "12"], ["1E400", "12"]),
        # As programs write large and small numbers.
        (["1E+05", "7"], [100000.0, 7.0]),
        (["1.5E3", "7"], [1500.0, 7.0]),
        (["1E5", "2.5"], [100000.0, 2.5]),
    ],
)
def test_codes_with_an_e_are_not_numbers(tmp_path, store, values, read_as):
    lines = "".join(f"{n},{value}\n" for n, value in enumerate(values))
    upload(tmp_path, store, f"n,code\n{lines}", "parts.csv")
    with FilesDataSource(store.url, store.directory.parent) as source:
        rows = source.execute("SELECT code FROM parts ORDER BY n").rows
    assert [row[0] for row in rows] == read_as


def test_long_whole_numbers_keep_every_digit(tmp_path):
    ids = [12345678901234567890, 12345678901234567891]
    _, types, found = imported(tmp_path, f"id,n\n{ids[0]},1\n{ids[1]},2\n")
    assert types["id"] == "DECIMAL(38,0)"
    assert [int(row[0]) for row in found.fetchall()] == ids
    longer = ["1" * 40, "1" * 39 + "2"]
    _, types, found = imported(tmp_path, "id\n" + "\n".join(longer) + "\n")
    assert [row[0] for row in found.fetchall()] == longer


@pytest.mark.parametrize(
    ("text", "column", "values"),
    [
        ('i,t\na,"$1,200.50"\nb,$3.00\nc,-$4\nd,\n', "t", [1200.5, 3.0, -4.0, None]),
        ("i,rate\na,12%\nb,3.5%\n", "rate_percent", [12.0, 3.5]),
        ('i,rate\na,"1,234%"\nb,"12,000.5%"\n', "rate_percent", [1234.0, 12000.5]),
        ('i,rate\na,"12,5%"\nb,"1,234%"\n', "rate_percent", [12.5, 1.234]),
        ("i;t\nA;1.234,50\nB;2,00\n", "t", [1234.5, 2.0]),
        ('i,t\nx,"1,200"\ny,"3,400"\n', "t", [1200.0, 3400.0]),
        # Nothing says what these mean, so they stay as they are.
        ("i;t\na;€1.234\nb;€2.500\n", "t", ["€1.234", "€2.500"]),
        ("i,t\na,$5\nb,€6\n", "t", ["$5", "€6"]),
        ("i,t\na,1-2\nb,x\n", "t", ["1-2", "x"]),
        ("i,t\na,+4712345678\nb,00123\n", "t", ["+4712345678", "00123"]),
    ],
)
def test_amounts_become_numbers(tmp_path, text, column, values):
    _, types, found = imported(tmp_path, text)
    assert [row[list(types).index(column)] for row in found.fetchall()] == values


@pytest.mark.parametrize(
    ("text", "noted"),
    [
        ("d\n01/02/2026\n03/04/2026\n", True),
        ("d\n01/02/2026\n31/04/2026\n".replace("31/04", "30/04"), False),
        ("d\n2026-01-02\n", False),
    ],
)
def test_says_how_unclear_dates_were_read(tmp_path, text, noted):
    table, types, _ = imported(tmp_path, text)
    assert types["d"] == "DATE"
    assert any("day first" in note for note in table.notes) is noted


@pytest.mark.parametrize("quote", ["", '"'])
def test_a_very_long_cell_is_read_whole(tmp_path, quote):
    path = tmp_path / "long.csv"
    long = "x" * 3_000_000
    path.write_text(f"id,body\n1,short\n2,{quote}{long}{quote}\n3,end\n")
    table = import_csv(path, "long", "long.csv", tmp_path / "out")
    assert (table.rows, table.notes) == (3, [])
    rows = duckdb.sql(
        f"SELECT id, length(body) FROM '{tmp_path}/out/long.parquet'"
    ).fetchall()
    assert rows == [(1, 5), (2, 3_000_000), (3, 3)]


def test_a_long_cell_over_many_lines_and_a_file_of_one_row(tmp_path):
    lines = ("x" * 99 + "\n") * 30_000
    for name, text in (
        ("lines", f'id,body\n1,"{lines}"\n2,b\n'),
        ("one", f"id,body\n1,{'x' * 2_500_000}\n"),
    ):
        (tmp_path / f"{name}.csv").write_text(text)
        table = import_csv(
            tmp_path / f"{name}.csv", name, f"{name}.csv", tmp_path / "out"
        )
        assert table.rows == (2 if name == "lines" else 1)


def test_a_row_too_long_to_read_is_explained(tmp_path, monkeypatch):
    monkeypatch.setattr(csv_importer, "LONGEST_ROW", 3 * 1024**2)
    (tmp_path / "huge.csv").write_text(f"id,body\n1,{'x' * 4_000_000}\n")
    with pytest.raises(ConfigurationError, match="has a row that is longer than 3 MB"):
        import_csv(tmp_path / "huge.csv", "huge", "huge.csv", tmp_path / "out")


def test_files_sent_together_do_not_replace_each_other(tmp_path):
    store = FileStore.create(tmp_path / "files")
    sent: set[str] = set()
    found = []
    for i, name in enumerate(["sales.csv", "sales.csv", "Sales.CSV", "other.csv"]):
        (tmp_path / "up.csv").write_text(f"n\n{i}\n")
        found += store.add_beside(tmp_path / "up.csv", name, sent)
    assert [t.name for t in found] == ["sales", "sales_2", "sales_3", "other"]
    assert [len(t.notes) for t in found] == [0, 1, 1, 0]
    with FilesDataSource(store.url, store.directory.parent) as source:
        rows = "SELECT n FROM sales UNION ALL SELECT n FROM sales_3 ORDER BY 1"
        assert source.execute(rows).rows == [[0], [2]]
    # Sent again later, a file replaces its own table, but no other one's.
    again: set[str] = set()
    first = store.add_beside(tmp_path / "up.csv", "sales.csv", again)
    second = store.add_beside(tmp_path / "up.csv", "sales.csv", again)
    assert first[0].replaced and not second[0].replaced
    assert second[0].name == "sales_4"
    assert not list(store.directory.glob(".new-*"))


def test_months_are_not_turned_into_days(store):
    with FilesDataSource(store.url, store.directory.parent) as source:
        rows = source.execute(
            "SELECT INTERVAL '1 month 3 days', INTERVAL '2 years', NULL::INTERVAL"
        ).rows
    assert rows == [["1 month 3 days", "2 years", None]]


def test_a_closed_source_says_so(store):
    source = FilesDataSource(store.url, store.directory.parent)
    source.get_schema()
    source.close()
    with pytest.raises(QueryExecutionError, match="closed meanwhile"):
        source.execute("SELECT 1")


def test_values_after_many_rows_are_read_as_exactly_as_the_first(tmp_path, store):
    text = "zip,price,at\n" + "10115,7,2026-01-03\n" * 21_000
    text += "02134,19.49,2026-01-04 13:45:10\n"
    [table] = upload(tmp_path, store, text, "sales.csv")
    assert table.rows == 21_001
    with FilesDataSource(store.url, store.directory.parent) as source:
        last = 'SELECT zip, price, hour("at") FROM sales WHERE price > 7'
        assert source.execute(last).rows == [["02134", 19.49, 13]]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("i;m;p\nA;1.234;12,50\nB;2.500;1.012,50\n", [1234, 2500]),
        ("i;m;p\nA;1.234;12,50\nB;999;0,5\n", [1234, 999]),
        ("i;m;p\nA;1.234.567;12,50\nB;-2.500;0,5\n", [1234567, -2500]),
        ("i;m;p\nA;1.234;12,5 %\nB;2.500;3 %\n", [1234, 2500]),
        ("i;m;p\nA;€1.234;12,50\nB;€2.500;3,10\n", [1234, 2500]),
        ("i;m;p\nA;1,234;12,50\nB;2,500;3,10\n", [1.234, 2.5]),
        ("i;m %;p\nA;12.500 %;12,50\nB;2 %;3,10\n", [12500, 2]),
        ('i,m,p\nA,1.234,"12,50"\nB,2.500,"3,10"\n', [1234, 2500]),
        # Dots that are for decimals, here or in another column.
        ("i;m;p\nA;0.125;12,50\nB;2.500;3,10\n", [0.125, 2.5]),
        ("i;m;w\nA;1.234;1.5\nB;2.500;7.25\n", [1.234, 2.5]),
        ("i,m,p\nA,1.234,12\nB,2.500,3\n", [1.234, 2.5]),
        ('i,m,p\nA,"1,234","1,200.50"\nB,"2,500","3.10"\n', [1234, 2500]),
    ],
)
def test_one_decimal_comma_tells_how_the_whole_file_is_written(
    tmp_path, store, text, expected
):
    [table] = upload(tmp_path, store, text, "numbers.csv")
    with FilesDataSource(store.url, store.directory.parent) as source:
        rows = source.execute(f"SELECT {table.columns[1]} FROM numbers ORDER BY i").rows
    assert [value for [value] in rows] == expected


def test_what_was_done_with_dots_is_said(tmp_path, store):
    [clear] = upload(tmp_path, store, "i;m;p\nA;1.234;12,50\n", "clear.csv")
    assert clear.notes[0].startswith("m: 1.234 was read as 1234")
    [unclear] = upload(tmp_path, store, "i;m\nA;1.234\n", "unclear.csv")
    assert unclear.notes[0].startswith("The dots in m were read as decimal points")
    [english] = upload(tmp_path, store, "i,m\nA,1.234\n", "english.csv")
    assert english.notes == []


def test_codes_stay_as_they_are_next_to_decimal_commas(tmp_path, store):
    upload(tmp_path, store, "z;p\n02134;12,50\n10115;3,10\n", "codes.csv")
    with FilesDataSource(store.url, store.directory.parent) as source:
        assert source.execute("SELECT z FROM codes").rows == [["02134"], ["10115"]]


@pytest.mark.parametrize(
    ("text", "months"),
    [
        # The day after the 12th in one column tells about the other.
        ("day,at\n02/14/2026,02/03/2026 10:11:12\n", [2, 2]),
        ("day,at\n02/03/2026,02/14/2026 10:11:12\n", [2, 2]),
        ("day,at\n14/02/2026,02/03/2026 10:11:12\n", [2, 3]),
        ("day,at\n02/03/2026,02/03/2026 10:11:12\n", [3, 3]),
        ("day,at\n02-03-2026,02-14-2026 10:11:12\n", [2, 2]),
        ("day,at\n02/03/2026,02/14/2026 10:11:12,extra\n", [2, 2]),
    ],
)
def test_dates_and_times_of_a_file_have_one_order(tmp_path, store, text, months):
    upload(tmp_path, store, text, "log.csv")
    with FilesDataSource(store.url, store.directory.parent) as source:
        read = 'SELECT month("day"), month("at") FROM log'
        assert source.execute(read).rows == [months]


def test_dots_are_explained_also_when_rows_have_more_values(tmp_path, store):
    [table] = upload(tmp_path, store, "i;m\nA;1.234\nB;2.500;x\n", "uneven.csv")
    assert any(note.startswith("The dots in m") for note in table.notes)


def test_a_column_that_only_begins_with_times_stays_text(tmp_path, store):
    rows = "02/14/2026 10:11:12\n" * 200 + "later\n"
    upload(tmp_path, store, f"at\n{rows}", "log.csv")
    with FilesDataSource(store.url, store.directory.parent) as source:
        last = 'SELECT "at" FROM log WHERE "at" = \'later\''
        assert source.execute(last).rows == [["later"]]
