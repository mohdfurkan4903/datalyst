"""Sources whose files only a locked process opens: the same answers as without it, and
nothing a file or a helper does harms the server."""

import json
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import duckdb
import pytest

from datalyst.connectors import locked
from datalyst.connectors.files import FilesDataSource, FileStore, LockedFilesDataSource
from datalyst.connectors.sqlite import LockedSQLiteDataSource, SQLiteDataSource
from datalyst.connectors.values import pack, unpack
from datalyst.core import isolated
from datalyst.core.exceptions import FilesMissingError, QueryExecutionError
from datalyst.core.models import ColumnRef, TableRef
from tests.sqlite_files import make

PYTHON = sys.executable
VALUES = """
SELECT 1::TINYINT AS i, 170141183460469231731687303715884105727::HUGEINT AS huge,
  1.5::DOUBLE AS d, 'nan'::DOUBLE AS nan, '-inf'::FLOAT AS inf,
  12345678901234567890.12::DECIMAL(30, 2) AS dec, true AS b, NULL AS nothing,
  DATE '2026-02-28' AS day, TIMESTAMP '2026-02-28 13:14:15.123456' AS at,
  TIMESTAMPTZ '2026-02-28 13:14:15+05:30' AS zoned, TIME '01:02:03.5' AS t,
  INTERVAL '3 days 4 seconds' AS span, 'a\u20ac\U0001f600 "x"\n' AS s,
  '\\xFF\\x00'::BLOB AS raw, uuid '7b1c9b1e-6a9f-4f0e-9d3f-0a1b2c3d4e5f' AS id,
  [1, NULL, 3] AS l, {'a': DATE '2026-01-01', 'b': [1.5::DECIMAL(4, 2)]} AS st,
  MAP {'k': 1} AS m
"""


@pytest.fixture
def files(tmp_path):
    store = FileStore.create(tmp_path / "files")
    duckdb.sql(f"COPY ({VALUES}) TO '{store.directory}/every.parquet'")
    (tmp_path / "up.csv").write_text("id,name\n1,a\n2,b\n")
    store.add(tmp_path / "up.csv", "people.csv")
    plain = FilesDataSource(store.url, tmp_path / "files")
    behind = LockedFilesDataSource(store.url, tmp_path / "files")
    yield plain, behind
    plain.close()
    behind.close()


@pytest.fixture
def shops(tmp_path):
    path = make(tmp_path / "db" / "shop.db")
    behind = LockedSQLiteDataSource(path)
    yield SQLiteDataSource(path), behind
    behind.close()


@pytest.mark.parametrize(
    "ask",
    [
        lambda source: source.execute("SELECT * FROM people"),
        lambda source: source.fingerprints(),
        lambda source: source.describe_tables(),
    ],
)
def test_a_missing_folder_is_not_taken_for_missing_tables(tmp_path, ask):
    """As when a program is started without the folder's setting, or before a backup
    is back in its place: the tables would be forgotten."""
    url = f"files://{'0' * 32}"
    with (
        LockedFilesDataSource(url, tmp_path / "elsewhere") as source,
        pytest.raises(FilesMissingError, match="DATALYST__FILES__DIR"),
    ):
        ask(source)


@pytest.mark.parametrize("kind", ["files", "shops"])
def test_every_answer_is_the_same(kind, request):
    plain, behind = request.getfixturevalue(kind)
    tables = plain.describe_tables()
    refs = [TableRef(schema_name=t.schema_name, name=t.name) for t in tables]
    assert len(refs) > 1
    assert behind.describe_tables() == tables == behind.get_schema().tables
    assert behind.describe_tables(refs[:1]) == tables[:1]
    assert behind.describe_tables([]) == []
    assert behind.fingerprints() == plain.fingerprints()
    behind.check()
    for table, ref in zip(tables, refs, strict=True):
        one, other = plain.sample_rows(ref, 5), behind.sample_rows(ref, 5)
        assert (one.columns, len(one.rows)) == (other.columns, len(other.rows))
        columns = [ColumnRef(table=ref, column=c.name) for c in table.columns]
        for column in columns:
            assert behind.top_values(column) == plain.top_values(column)
        assert behind.containment(columns[0], columns[0]) == plain.containment(
            columns[0], columns[0]
        )
    for name in ("dialect", "sql_dialect", "default_schema", "text_date_function"):
        assert getattr(behind, name) == getattr(plain, name)


def test_values_keep_their_types(files):
    plain, behind = files
    one, other = (s.execute("SELECT * FROM every").rows[0] for s in (plain, behind))
    assert [type(v) for v in one] == [type(v) for v in other]
    assert [str(v) for v in one] == [str(v) for v in other]  # nan is not nan


def test_values_of_any_depth_come_back():
    value = {("a", 1): [b"\x00", {"x": (None, 1.5)}]}
    assert unpack(json.loads(json.dumps(pack(value)))) == value


def test_refusals_are_worded_the_same(files, shops):
    for (plain, behind), query in (
        (files, "SELECT nope FROM people"),
        (shops, "SELECT nope FROM orders"),
        (shops, "SELECT * FROM nothing_here"),
    ):
        with pytest.raises(QueryExecutionError) as one:
            plain.execute(query)
        with pytest.raises(QueryExecutionError) as other:
            behind.execute(query)
        assert str(one.value) == str(other.value)


def test_new_tables_are_seen_by_a_helper_that_is_reused(files, tmp_path):
    _, behind = files
    assert len(behind.describe_tables()) == 2
    (tmp_path / "up.csv").write_text("id\n7\n")
    FileStore(tmp_path / "files", behind.directory.name).add(
        tmp_path / "up.csv", "later.csv"
    )
    assert behind.execute("SELECT id FROM later").rows == [[7]]
    assert len(behind._idle) == 1


def test_helpers_are_reused_limited_and_ended(shops, monkeypatch):
    _, behind = shops
    monkeypatch.setattr(locked, "MOST_HELPERS", 2)
    behind._turns = threading.BoundedSemaphore(2)
    threads = [
        threading.Thread(target=behind.execute, args=("SELECT 1",)) for _ in range(12)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    processes = [helper._process for *_, helper in behind._idle]
    assert 1 <= len(processes) <= 2
    monkeypatch.setattr(locked, "IDLE_SECONDS", 0.1)
    time.sleep(0.15)
    behind._sweep()
    assert behind._idle == []
    assert all(p.poll() is not None for p in processes)


def test_a_helper_that_died_is_replaced(shops):
    _, behind = shops
    behind.check()
    behind._idle[0][2]._process.kill()
    assert behind.execute("SELECT count(*) FROM orders").rows == [[300]]


def helper(tmp_path, monkeypatch, code: str) -> None:
    """What a process that was taken over could answer instead."""
    script = tmp_path / "python"
    script.write_text(f"#!{PYTHON}\nimport sys, time\n{code}\n")
    script.chmod(0o755)
    monkeypatch.setattr(isolated.sys, "executable", str(script))


@pytest.mark.parametrize(
    "code",
    [
        "sys.exit(0)",
        "print('no json', flush=True); time.sleep(9)",
        "print('[1]', flush=True); time.sleep(9)",
        "print('[' * 200000, flush=True); time.sleep(9)",
        "print('{}', flush=True); time.sleep(9)",
        "import os; os.abort()",
    ],
)
def test_nonsense_from_a_helper_is_an_error_like_any_other(
    shops, tmp_path, monkeypatch, code
):
    helper(tmp_path, monkeypatch, code)
    with pytest.raises(QueryExecutionError, match="could not be read"):
        shops[1].execute("SELECT 1")


def test_a_helper_can_neither_hang_nor_flood_the_server(shops, tmp_path, monkeypatch):
    helper(tmp_path, monkeypatch, "time.sleep(60)")
    monkeypatch.setattr(locked, "MARGIN_SECONDS", 0.5)
    shops[1]._timeout = 0.5
    started = time.monotonic()
    with pytest.raises(QueryExecutionError, match="longer than"):
        shops[1].check()
    assert time.monotonic() - started < 5

    monkeypatch.setattr(isolated, "MOST_BYTES", 1_000_000)
    helper(tmp_path, monkeypatch, "while True: sys.stdout.write('x' * 65536)")
    shops[1]._timeout = 20
    with pytest.raises(QueryExecutionError, match="could not be read"):
        shops[1].check()
    done = isolated.run("any", [], {}, 20)
    assert done.returncode != 0 and len(done.stdout) <= 1_000_001


def test_the_server_never_opens_a_file_from_outside(tmp_path):
    """The whole way of an upload and a question, with the libraries that read files
    made unusable in the server's process."""
    code = """
import sys, sqlite3, duckdb
from pathlib import Path
def refused(*a, **k): raise AssertionError("opened in the server")
sqlite3.connect = duckdb.connect = refused
from datalyst.config import Settings
from datalyst.connectors import create_datasource
from datalyst.connectors.files import FileStore
from datalyst.connectors.sqlite import SQLiteStore
root = Path(sys.argv[1])
for store, name, sql in (
    (SQLiteStore, "shop.db", "SELECT count(*) FROM orders"),
    (FileStore, "a.csv", "SELECT count(*) FROM a"),
):
    made = store.create(root / "files")
    (made.save if store is SQLiteStore else made.add)(root / name, name)
    with create_datasource(made.url, Settings(files_dir=str(root / "files"))) as source:
        source.check(); source.fingerprints(); source.describe_tables()
        print(source.execute(source.validate(sql)).rows)
"""
    make(tmp_path / "shop.db")
    (tmp_path / "a.csv").write_text("x\n1\n")
    done = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ["[[300]]", "[[1]]"]


@pytest.mark.skipif(sys.platform != "linux", reason="Linux only")
@pytest.mark.parametrize("wal", [False, True])
def test_a_helper_is_locked(tmp_path, wal):
    path = make(tmp_path / "db" / "shop.db")
    if wal:
        writer = sqlite3.connect(path)
        writer.execute("PRAGMA journal_mode = WAL")
        writer.execute("CREATE TABLE extra (a)")
    with LockedSQLiteDataSource(path) as source:
        assert source.execute("SELECT count(*) FROM orders").rows == [[300]]
        (*_, allowed, one), = source._idle  # fmt: skip
        status = Path(f"/proc/{one._process.pid}/status").read_text()
    assert allowed[1] is wal
    assert "Seccomp:\t2" in status and "NoNewPrivs:\t1" in status
