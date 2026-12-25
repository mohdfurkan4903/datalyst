import os
import random
import sqlite3
import subprocess
import sys
import threading
import time

import pytest

from datalyst.config import Settings, get_boot_settings
from datalyst.connectors import create_datasource
from datalyst.connectors.sqlite import (
    LockedSQLiteDataSource,
    SQLiteDataSource,
    SQLiteQueryValidator,
    SQLiteStore,
    allowed_file,
    row_estimates,
)
from datalyst.connectors.sqlite import connection as sqlite_connection
from datalyst.core.exceptions import (
    ConfigurationError,
    QueryExecutionError,
    UnsafeQueryError,
)
from datalyst.core.models import ColumnRef, TableKind, TableRef
from tests.sqlite_files import make


@pytest.fixture
def shop(tmp_path):
    return make(tmp_path / "shop.db")


@pytest.fixture(params=[SQLiteDataSource, LockedSQLiteDataSource])
def opened(request):
    """How a file is opened: here, and as the server does it, in a locked process."""
    sources = []

    def run(*args, **options):
        sources.append(request.param(*args, **options))
        return sources[-1]

    yield run
    for source in sources:
        source.close()


@pytest.fixture
def source(opened, shop):
    return opened(shop, timeout_seconds=5)


def ref(name):
    return TableRef(schema_name="main", name=name)


# --- reading the schema ---------------------------------------------------


def test_reads_tables_views_and_keys(source):
    tables = {t.name: t for t in source.get_schema().tables}
    # The broken view and the full-text table's internal tables are left out.
    assert set(tables) == {
        "Customers",
        "orders",
        "order items",
        "lost",
        "paid_orders",
        "notes",
    }
    assert tables["paid_orders"].kind == TableKind.VIEW
    assert tables["Customers"].row_estimate == 50
    assert tables["order items"].primary_key == ["order_id", "line"]
    # "REFERENCES customers" means its primary key; names keep their own case.
    key = tables["orders"].foreign_keys[0]
    assert (key.column, key.references_table, key.references_column) == (
        "customer_id",
        "main.Customers",
        "id",
    )
    assert tables["order items"].foreign_keys[0].references_column == "id"
    assert tables["lost"].foreign_keys == []


def test_types_say_what_is_stored(source):
    tables = {t.name: t for t in source.get_schema().tables}
    types = {
        f"{t.name}.{c.name}": c.data_type for t in tables.values() for c in t.columns
    }
    assert types["Customers.full_name"] == "TEXT"
    assert types["Customers.joined"] == "TEXT"  # declared DATE, holds 02/02/2023
    assert types["Customers.seen_at"] == "INTEGER"  # declared DATETIME, seconds
    assert types["orders.total"] == "DECIMAL(10, 2)"
    assert types["orders.note"] == "TEXT"  # declared without a type
    assert types["order items.amount"] == "REAL"  # a generated column
    assert types["paid_orders.total"] == "REAL"
    nullable = {c.name: c.nullable for c in tables["Customers"].columns}
    assert nullable["full_name"] is False and nullable["country"] is True


def test_big_tables_are_not_counted_in_full(tmp_path, monkeypatch):
    monkeypatch.setattr(row_estimates, "COUNT_ROWS_UP_TO", 10)
    path = make(
        tmp_path / "big.db",
        """
        CREATE TABLE seq (id INTEGER PRIMARY KEY, v TEXT);
        WITH RECURSIVE n (i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 40)
        INSERT INTO seq SELECT i, 'x' FROM n;
        CREATE TABLE far (id INTEGER PRIMARY KEY);
        INSERT INTO far SELECT id * 1000000000000 FROM seq;
        CREATE TABLE keyed (k TEXT PRIMARY KEY) WITHOUT ROWID;
        INSERT INTO keyed SELECT 'k' || id FROM seq;
        CREATE TABLE odd (rowid TEXT, oid TEXT, _rowid_ TEXT);
        INSERT INTO odd SELECT 'a', 'b', 'c' FROM seq;
        """,
    )
    rows = {f.table.name: f.row_estimate for f in SQLiteDataSource(path).fingerprints()}
    assert rows["seq"] == 40
    assert 10 <= rows["far"] < 10_000  # not a trillion
    assert rows["keyed"] is None and rows["odd"] is None


def test_fingerprints_change_only_for_the_altered_table(source, shop):
    before = {f.table.name: f.fingerprint for f in source.fingerprints()}
    conn = sqlite3.connect(shop)
    conn.execute("INSERT INTO orders (id, customer_id) VALUES (999, 1)")
    conn.execute("ALTER TABLE lost ADD COLUMN why TEXT")
    conn.commit()
    conn.close()
    after = {f.table.name: f.fingerprint for f in source.fingerprints()}
    assert {n for n in after if after[n] != before[n]} == {"lost"}


def test_samples_values_and_containment(source):
    assert source.sample_rows(ref("order items"), 5).row_count == 5
    assert source.sample_rows(ref("paid_orders"), 5).row_count == 5
    status = ColumnRef(table=ref("orders"), column="status")
    assert {v.value: v.count for v in source.top_values(status)} == {
        "new": 100,
        "paid": 100,
        "shipped": 100,
    }
    child = ColumnRef(table=ref("orders"), column="customer_id")
    parent = ColumnRef(table=ref("Customers"), column="id")
    assert source.containment(child, parent).ratio == 1.0
    assert source.containment(parent, status).ratio == 0.0


# --- answering queries ----------------------------------------------------


def test_runs_queries_and_truncates(opened, shop):
    source = opened(shop, max_rows=10)
    result = source.execute("SELECT id FROM main.orders ORDER BY id")
    assert result.row_count == 10 and result.truncated
    assert not source.execute("SELECT id FROM orders LIMIT 10").truncated
    assert source.execute("SELECT id FROM orders WHERE 0").columns == ["id"]
    assert source.execute("SELECT body FROM notes WHERE notes MATCH 'gift'").rows == [
        ["gift wrap"]
    ]


def test_odd_values_are_returned(opened, tmp_path):
    path = make(
        tmp_path / "odd.db",
        "CREATE TABLE t (a); INSERT INTO t VALUES (CAST(x'ff41' AS TEXT)), (x'00ff'),"
        " (9e999), (9223372036854775807), (NULL);",
    )
    result = opened(path).execute("SELECT a FROM t")
    assert result.rows[0][0] == "\ufffdA"
    assert '"00ff"' in result.model_dump_json()
    values = opened(path).top_values(ColumnRef(table=ref("t"), column="a"))
    assert len(values) == 3  # neither the blob nor the empty cell


def test_errors_are_clear(source):
    for query, message in (
        ("SELECT nope FROM orders", r'^Column "nope" does not exist'),
        ("SELECT 1 FROM nope", r'^Relation "nope" does not exist'),
        # Not the text 'nope', as SQLite would quietly read it.
        ('SELECT "nope" FROM orders', 'Column "nope" does not exist'),
        ("SELECT ?", "bindings"),
    ):
        with pytest.raises(QueryExecutionError, match=message):
            source.execute(query)


@pytest.mark.parametrize(
    "query",
    [
        "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n) SELECT count(*) FROM n",
        "SELECT count(*) FROM orders a, orders b, orders c, orders d",
    ],
)
def test_long_queries_are_stopped(opened, shop, query):
    started = time.monotonic()
    with pytest.raises(QueryExecutionError, match=r"longer than 0\.3 seconds"):
        opened(shop, timeout_seconds=0.3).execute(query)
    assert time.monotonic() - started < 3


def test_huge_values_are_refused_and_huge_results_cut(opened, shop):
    source = opened(shop)
    with pytest.raises(QueryExecutionError, match="too large"):
        source.execute(
            "SELECT length(group_concat(printf('%.*c', 900000, 'x'))) FROM orders"
        )
    result = source.execute("SELECT printf('%.*c', 9000000, 'x') FROM orders")
    assert all(len(cell) < 200_000 for (cell,) in result.rows)


# --- nothing can be changed or escaped ------------------------------------


@pytest.mark.parametrize(
    "query",
    [
        "DELETE FROM orders",
        "INSERT INTO orders (id, customer_id) VALUES (1000, 1)",
        "UPDATE orders SET status = 'new'",
        "DROP TABLE orders",
        "CREATE TABLE x (a)",
        "CREATE TEMP TABLE x (a)",
        "ATTACH DATABASE '/etc/hosts' AS other",
        "VACUUM INTO '/tmp/copy.db'",
        "PRAGMA writable_schema = ON",
        "PRAGMA table_info(orders)",
        "SELECT load_extension('x')",
        "SELECT * FROM pragma_database_list",
    ],
)
def test_the_connection_itself_refuses_changes_and_escapes(source, shop, query):
    """Without the validator, as if it had missed something."""
    before = shop.read_bytes()
    with pytest.raises(QueryExecutionError):
        source.execute(query)
    assert shop.read_bytes() == before


@pytest.mark.parametrize(
    "query",
    [
        "DELETE FROM orders",
        "WITH x AS (SELECT 1) DELETE FROM orders",
        "SELECT 1; DROP TABLE orders",
        "ATTACH 'x' AS y",
        "PRAGMA table_info(orders)",
        "SELECT * FROM pragma_database_list()",
        "SELECT load_extension('x')",
        "SELECT LOAD_EXTENSION('x', 'y')",
        "SELECT readfile('/etc/passwd')",
        "SELECT writefile('/tmp/x', 'y')",
        "SELECT randomblob(1000000000)",
        "VACUUM",
        "",
    ],
)
def test_the_validator_refuses_them_first(query):
    with pytest.raises(UnsafeQueryError):
        SQLiteQueryValidator().validate(query)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT strftime('%Y-%m', placed_on) AS m, sum(total) FROM main.orders GROUP BY 1",
        "WITH p AS (SELECT * FROM orders) SELECT count(*) FROM p",
        "SELECT id, row_number() OVER (ORDER BY total DESC) FROM orders LIMIT 3",
        'SELECT sum(amount) FROM main."order items"',
        "SELECT julianday('now') - julianday(placed_on) FROM orders",
        "SELECT group_concat(status, ', ') FROM (SELECT DISTINCT status FROM orders)",
        (
            "SELECT full_name FROM Customers WHERE full_name LIKE 'customer 1%' "
            "UNION SELECT note FROM orders"
        ),
        "SELECT value FROM json_each('[1, 2]')",
        "SELECT substr(joined, 7, 4) || '-' || substr(joined, 4, 2) FROM Customers",
    ],
)
def test_ordinary_queries_are_allowed_and_run(source, query):
    assert source.execute(source.validate(query)).row_count > 0


def test_a_hostile_file_cannot_use_its_own_schema(opened, tmp_path):
    path = make(
        tmp_path / "bad.db",
        """
        CREATE TABLE t (a);
        INSERT INTO t VALUES (1);
        CREATE VIEW ext AS SELECT load_extension('/tmp/evil') AS a FROM t;
        CREATE VIEW endless AS WITH RECURSIVE n (i) AS (
            SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT max(i) AS a FROM n;
        """,
    )
    source = opened(path, timeout_seconds=0.3)
    with pytest.raises(QueryExecutionError):
        source.execute("SELECT * FROM ext")
    with pytest.raises(QueryExecutionError, match="longer than"):
        source.execute("SELECT * FROM endless")
    # Reading its columns' types must not hang either.
    started = time.monotonic()
    try:
        source.describe_tables()
    except QueryExecutionError:
        pass
    assert time.monotonic() - started < 3


# --- files that change, are busy, damaged or not SQLite ----------------------


def test_sees_what_another_program_writes(source, shop):
    writer = sqlite3.connect(shop)
    writer.execute("PRAGMA journal_mode = WAL")
    count = "SELECT count(*) FROM orders"
    assert source.execute(count).rows == [[300]]
    writer.execute("INSERT INTO orders (id, customer_id) VALUES (1000, 1)")
    assert source.execute(count).rows == [[300]]  # not committed yet
    writer.commit()
    assert source.execute(count).rows == [[301]]
    writer.close()


def test_a_locked_database_is_reported(source, shop, monkeypatch):
    monkeypatch.setattr(sqlite_connection, "BUSY_SECONDS", 0.1)
    # A process of its own, as closing any file ends all locks a process has on it.
    code = (
        "import sqlite3, sys\n"
        "conn = sqlite3.connect(sys.argv[1], isolation_level=None)\n"
        "conn.execute('BEGIN EXCLUSIVE'); print('locked', flush=True)\n"
        "input(); conn.execute('COMMIT')"
    )
    with subprocess.Popen(
        [sys.executable, "-c", code, str(shop)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as writer:
        assert writer.stdout.readline() == "locked\n"
        with pytest.raises(QueryExecutionError, match="Another program is writing"):
            source.execute("SELECT 1 FROM orders")
        writer.communicate("\n")
    assert source.execute("SELECT 1 FROM orders").row_count == 300


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs permissions")
def test_wal_databases_in_a_read_only_folder(opened, tmp_path):
    folder = tmp_path / "ro"
    path = make(folder / "app.db", "PRAGMA journal_mode = WAL; CREATE TABLE t (a);")
    conn = sqlite3.connect(path)
    conn.execute("INSERT INTO t VALUES (1)")
    conn.commit()
    conn.close()
    for extra in ("-wal", "-shm"):
        path.with_name(path.name + extra).unlink(missing_ok=True)
    folder.chmod(0o555)
    try:
        source = opened(path)
        assert source.execute("SELECT count(*) FROM t").rows == [[1]]
        assert sorted(os.listdir(folder)) == ["app.db"]
    finally:
        folder.chmod(0o755)


def test_a_change_during_an_unlocked_read_is_noticed(shop, monkeypatch):
    monkeypatch.setattr(sqlite_connection, "_needs_unlocked_read", lambda path: True)
    with (
        pytest.raises(QueryExecutionError, match="changed while"),
        sqlite_connection.connect(shop, seconds=5) as conn,
    ):
        conn.execute("SELECT 1").fetchone()
        os.utime(shop, (1, 1))


def test_many_questions_at_once(source):
    failures = []

    def run():
        try:
            assert source.execute("SELECT count(*) FROM orders").rows == [[300]]
        except (QueryExecutionError, AssertionError) as e:
            failures.append(e)

    threads = [threading.Thread(target=run) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert failures == []


def test_unusable_files_are_explained(opened, tmp_path):
    text = tmp_path / "notes.db"
    text.write_text("just some text, long enough to have a header")
    empty = tmp_path / "empty.db"
    empty.touch()
    for path, message in (
        (tmp_path / "missing.db", "no file 'missing.db'"),
        (text, "not a SQLite 3 database, or it is encrypted"),
        (empty, "not a SQLite 3 database"),
        (tmp_path, "is a folder"),
    ):
        with pytest.raises(QueryExecutionError, match=message):
            opened(path).check()
    assert not (tmp_path / "missing.db").exists()


# --- which files may be opened ----------------------------------------------


def test_only_files_in_the_folder_are_allowed(tmp_path):
    root = tmp_path / "dbs"
    make(root / "sub" / "my shop.db", "CREATE TABLE t (a)")
    secret = make(tmp_path / "secret.db", "CREATE TABLE t (a)")
    (root / "link.db").symlink_to(secret)
    assert allowed_file("sqlite:///sub/my%20shop.db", str(root)).is_file()
    for url in (
        "sqlite:///../secret.db",
        "sqlite:///%2e%2e/secret.db",
        "sqlite:///sub/../../secret.db",
        "sqlite:///link.db",
        "sqlite:///",
        "sqlite:///.",
        "sqlite:///a%00b",
        "sqlite://shop.db",
        "sqlite:///shop.db?mode=rwc",
        "sqlite:///shop.db#x",
    ):
        with pytest.raises(ConfigurationError):
            allowed_file(url, str(root))
    # An absolute path is read as one inside the folder.
    assert allowed_file(f"sqlite:///{secret}", str(root)).is_relative_to(root.resolve())
    with pytest.raises(ConfigurationError, match="DATALYST_SQLITE_DIR"):
        allowed_file("sqlite:///shop.db", None)


def test_the_folder_comes_from_the_environment(tmp_path, monkeypatch):
    make(tmp_path / "shop.db")
    monkeypatch.setenv("DATALYST_SQLITE_DIR", str(tmp_path))
    get_boot_settings.cache_clear()
    try:
        with create_datasource("sqlite:///shop.db", Settings()) as source:
            source.check()
            assert source.dialect == "SQLite"
    finally:
        get_boot_settings.cache_clear()


# --- uploads ------------------------------------------------------------------


def test_uploads_are_checked_and_replaced_in_one_step(tmp_path, shop):
    store = SQLiteStore.create(tmp_path / "files")
    assert store.save(shop, "shop.db") == 6
    source = create_datasource(store.url, Settings(files_dir=str(tmp_path / "files")))
    before = {f.table.name: f.fingerprint for f in source.fingerprints()}
    newer = make(
        tmp_path / "newer.db", "CREATE TABLE only (a); INSERT INTO only VALUES (1)"
    )
    store.save(newer, "newer.db")
    assert {t.name for t in source.get_schema().tables} == {"only"}
    store.save(shop, "shop.db")
    after = {f.table.name: f.fingerprint for f in source.fingerprints()}
    assert all(after[name] != before[name] for name in before)  # read again

    damaged = tmp_path / "damaged.db"
    content = bytearray(shop.read_bytes())
    content[4096:12288] = b"\xff" * 8192
    damaged.write_bytes(content)
    nothing = make(tmp_path / "nothing.db", "PRAGMA user_version = 1")
    text = tmp_path / "text.db"
    text.write_text("not a database at all")
    for path in (damaged, nothing, text):
        with pytest.raises(ConfigurationError, match=path.name):
            store.save(path, path.name)
    assert source.execute("SELECT count(*) FROM orders").rows == [[300]]
    assert os.listdir(store.directory) == ["database.sqlite"]


def test_damaged_files_never_cause_an_unexpected_error(tmp_path, shop):
    """Random damage gives an answer or a clear error, never a crash or a hang."""
    rng = random.Random(7)
    good = shop.read_bytes()
    path = tmp_path / "f.db"
    store = SQLiteStore.create(tmp_path / "files")
    source = SQLiteDataSource(path, unchanging=True, timeout_seconds=1)
    failed = 0
    for attempt in range(150):
        data = bytearray(good)
        for _ in range(rng.choice([1, 5, 50, 500])):
            end = len(data) if attempt % 2 else 4096
            data[rng.randrange(16, end)] = rng.randrange(256)
        path.write_bytes(data)
        for action in (
            source.inspect,
            *([lambda: store.save(path, "f.db")] if attempt % 10 == 0 else []),
            source.get_schema,
            source.fingerprints,
            lambda: source.execute("SELECT * FROM orders JOIN Customers USING (id)"),
        ):
            try:
                action()
            except (ConfigurationError, QueryExecutionError):
                failed += 1
    assert failed > 50


def test_a_file_removed_before_it_is_opened(shop, monkeypatch):
    checked = []

    def check_then_remove(path, check=sqlite_connection.check_file):
        check(path)
        if not checked:
            checked.append(path)
            path.unlink()

    monkeypatch.setattr(sqlite_connection, "check_file", check_then_remove)
    with (
        pytest.raises(QueryExecutionError, match="There is no file"),
        sqlite_connection.connect(shop, seconds=5),
    ):
        pass
