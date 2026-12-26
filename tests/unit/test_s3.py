import gzip
import json
from uuid import uuid4

import duckdb
import pytest

from datalyst.connectors.files import FilesDataSource
from datalyst.connectors.s3 import S3Store, parts_folder, readable_files
from datalyst.connectors.s3.bucket import BucketClient
from datalyst.connectors.s3.tables import Part, group
from datalyst.core.connection import ConnectionSettings, S3Bucket, describe
from datalyst.core.exceptions import ConfigurationError
from tests.buckets import KEYS, storage
from tests.fake_google import ORDERS, workbook

MB = 1024 * 1024


@pytest.fixture(scope="module")
def server():
    with storage() as server:
        yield server


class Bucket:
    def __init__(self, server, tmp_path):
        self.name = f"b-{uuid4().hex[:12]}"
        self.server = server
        self.settings = server.bucket(self.name)
        self.store = S3Store.create(tmp_path)
        self.source = FilesDataSource(self.store.url, tmp_path)

    def put(self, files):
        self.server.put(self.name, files)

    def refresh(self, most=10 * MB, seconds=60, **changes):
        return self.store.refresh(
            S3Bucket(**{**self.settings, **changes}), most, seconds
        )

    def about(self, **changes):
        return self.store.about(S3Bucket(**{**self.settings, **changes}))

    def tables(self):
        return [f.table for f in self.store.files()]

    def query(self, sql):
        return self.source.execute(sql).rows


@pytest.fixture
def bucket(server, tmp_path):
    made = Bucket(server, tmp_path)
    yield made
    made.source.close()


def parquet(tmp_path, sql) -> bytes:
    path = tmp_path / f"{uuid4().hex}.parquet"
    duckdb.sql(f"COPY ({sql}) TO '{path}' (FORMAT parquet)")
    return path.read_bytes()


# --- Files and tables ---------------------------------------------------------------


def names(*files, bucket="acme"):
    """The tables for files given as "key" or ("key", columns)."""
    parts = []
    for file in files:
        key, columns = file if isinstance(file, tuple) else (file, "a b")
        parts.append(Part(key, "1", key, "x", False, tuple(columns.split())))
    return {g.name: [p.key for p in g.parts] for g in group(parts, bucket)}


@pytest.mark.parametrize(
    ("files", "table"),
    [
        (["orders-2026-01.csv", "orders-2026-02.csv"], "orders"),
        (["2026-01-31_orders.csv", "2026-02-28_orders.csv"], "orders"),
        (["orders_jan.csv", "orders_feb.csv"], "orders"),
        (["Orders Q1 (1).csv", "Orders Q1 (2).csv"], "orders_q1"),
        (["sales/part-00000.parquet", "sales/part-00001.parquet"], "sales"),
        (["sales/2026/01/data.csv", "sales/2026/02/data.csv"], "sales"),
        (["logs/year=2026/month=01/a1.csv", "logs/year=2026/month=02/a1.csv"], None),
        (["part-0.csv", "part-1.csv"], "acme"),
        ([f"events/{uuid4()}.csv", f"events/{uuid4()}.csv"], "events"),
        (["orders-2026-01.csv"], "orders"),
    ],
)
def test_a_series_of_files_is_one_table(files, table):
    found = names(*files)
    assert len(found) == 1 and next(iter(found.values())) == sorted(files)
    if table:
        assert table in found


def test_different_files_are_tables_of_their_own():
    assert set(names("orders.csv", "staff.csv")) == {"orders", "staff"}
    # The same name with other columns.
    found = names(("orders-1.csv", "a b"), ("orders-2.csv", "a c"))
    assert set(found) == {"orders_1", "orders_2"}
    # The same name in two folders.
    assert set(names("north/orders.csv", "south/orders.csv")) == {
        "orders",
        "south_orders",
    }
    assert len(names("x/a.csv", "x/A.csv", "x/a.parquet", ("y/a.csv", "q"))) == 2


def test_names_do_not_depend_on_the_order():
    files = ["b/x.csv", "a/x.csv", "a/y-1.csv", "a/y-2.csv"]
    assert names(*files) == names(*reversed(files))


# --- A bucket -------------------------------------------------------------------------


def test_all_kinds_of_files(bucket, tmp_path):
    bucket.put(
        {
            "in/orders-2026-01.csv": "id,amount\n1,10.5\n2,20\n",
            "in/orders-2026-02.csv": "id,amount\n3,n/a\n",
            "in/staff.csv.gz": gzip.compress(b"name,city\nAsha,Pune\n"),
            "in/book.xlsx": workbook({"Orders": ORDERS, "Extra": ORDERS}),
            "in/sales/dt=2026-01-01/part-0.parquet": parquet(tmp_path, "SELECT 1 AS n"),
            "in/sales/dt=2026-01-02/part-0.parquet": parquet(tmp_path, "SELECT 2 AS n"),
            "in/sales/_SUCCESS": "",
            "in/.hidden.csv": "a\n1\n",
            "in/_tmp/x.csv": "a\n1\n",
            "in/readme.md": "hello",
            "in/ग्राहक.csv": "नाम,शहर\nआशा,पुणे\n",
            "in/folder/": "",
            "other/skipped.csv": "a\n1\n",
            "in-old/skipped.csv": "a\n1\n",
        }
    )
    assert bucket.refresh(folder="/in/") == ([], False)
    # The sheet was read first, so the files get the folder's name in front.
    tables = ["extra", "in_orders", "orders", "sales", "staff", "ग्राहक"]
    assert bucket.tables() == tables
    assert bucket.query(
        "SELECT id, amount, source_file FROM in_orders ORDER BY id"
    ) == [
        [1, "10.5", "in/orders-2026-01.csv"],
        [2, "20.0", "in/orders-2026-01.csv"],
        [3, "n/a", "in/orders-2026-02.csv"],
    ]
    rows = bucket.query("SELECT n, CAST(dt + 1 AS VARCHAR) FROM sales ORDER BY n")
    assert rows == [[1, "2026-01-02"], [2, "2026-01-03"]]


def test_only_what_changed_is_fetched(bucket, monkeypatch):
    fetched = []
    fetch = BucketClient.fetch
    monkeypatch.setattr(
        BucketClient, "fetch", lambda s, f, t: (fetched.append(f.key), fetch(s, f, t))
    )
    bucket.put({f"sales-{n}.csv": f"id,n\n{n},1\n" for n in range(1, 4)})
    bucket.put({"staff.csv": "name\nAsha\n"})
    bucket.refresh()
    dates = {f.table: f.updated_at for f in bucket.store.files()}
    fetched.clear()
    bucket.refresh()
    assert not fetched
    assert {f.table: f.updated_at for f in bucket.store.files()} == dates

    bucket.put({"sales-2.csv": "id,n\n2,100\n", "sales-4.csv": "id,n\n4,1\n"})
    bucket.server.delete(bucket.name, "sales-1.csv")
    bucket.refresh()
    assert sorted(fetched) == ["sales-2.csv", "sales-4.csv"]
    assert bucket.query("SELECT sum(n), count(*) FROM sales") == [[102, 3]]
    after = {f.table: f.updated_at for f in bucket.store.files()}
    assert after["staff"] == dates["staff"] and after["sales"] > dates["sales"]
    kept = list((bucket.store.directory / ".parts").iterdir())
    assert len(kept) == 4  # nothing of earlier versions

    bucket.server.delete(bucket.name, "staff.csv")
    bucket.refresh()
    assert bucket.tables() == ["sales"]


def test_a_large_bucket_is_fetched_in_turns(bucket):
    bucket.put({"nums-1.csv": "id,n\n1,1\n"})
    bucket.refresh()
    bucket.put({f"nums-{n}.csv": f"id,n\n{n},1\n" for n in range(2, 5)})
    problems, more = bucket.refresh(seconds=0)
    assert more and "3 of 4 to go" in problems[0]
    # Never a total of half the files.
    assert bucket.query("SELECT count(*) FROM nums") == [[1]]
    assert bucket.refresh() == ([], False)
    assert bucket.query("SELECT count(*) FROM nums") == [[4]]


def test_a_bad_file_does_not_stop_the_others(bucket):
    bucket.put(
        {
            "good.csv": "a,b\n1,2\n",
            "bad.xlsx": b"PK not really",
            "bad.parquet": b"PAR1 no",
            "bad.csv.gz": b"plain",
            "empty.csv": "a,b\n",
            "large.csv": "a\n" + "123456789\n" * 200_000,
        }
    )
    problems, _ = bucket.refresh(most=MB)
    assert bucket.tables() == ["good"]
    assert len(problems) == 5
    assert "large.csv: It is larger than the 1 MB limit." in problems
    bucket.put({"empty.csv": "a,b\n3,4\n"})
    assert len(bucket.refresh()[0]) == 3
    assert bucket.tables() == ["empty", "good", "large"]
    # A good file that turns bad keeps its table.
    bucket.put({"good.csv": bytes(range(256))})
    problems, _ = bucket.refresh()
    assert any(p.startswith("good.csv") for p in problems)
    assert bucket.query("SELECT * FROM good") == [[1, 2]]


def test_a_file_without_rows_any_more_loses_its_table(bucket):
    bucket.put(
        {"today.csv": "a,b\n1,2\n", "day-1.csv": "n\n1\n", "day-2.csv": "n\n2\n"}
    )
    bucket.refresh()
    bucket.put({"today.csv": "a,b\n", "day-2.csv": "n\n"})
    problems, _ = bucket.refresh()
    assert any("today.csv" in p and "no data rows" in p for p in problems)
    assert bucket.tables() == ["day"]
    assert bucket.query("SELECT * FROM day") == [[1]]
    bucket.put({"today.csv": "a,b\n3,4\n"})
    bucket.refresh()
    assert bucket.query("SELECT * FROM today") == [[3, 4]]


def test_a_table_keeps_its_name(bucket):
    bucket.put({"z/orders.csv": "id,n\n1,1\n"})
    bucket.refresh()
    bucket.put(
        {
            "a/orders.csv": "id,n\n9,9\n",
            "book.xlsx": workbook({"Orders": ORDERS, "Extra": ORDERS}),
        }
    )
    bucket.refresh()
    assert bucket.query("SELECT id FROM orders") == [[1]]
    assert bucket.tables() == ["a_orders", "book_orders", "extra", "orders"]


def test_another_bucket_replaces_the_tables(bucket, server):
    bucket.put({"a.csv": "a\n1\n"})
    bucket.refresh()
    other = f"o-{uuid4().hex[:12]}"
    server.bucket(other)
    server.put(other, {"b.csv": "b\n1\n"})
    bucket.refresh(bucket=other)
    assert bucket.tables() == ["b"]


def test_a_source_file_column_of_the_files_own(bucket):
    bucket.put({f"nums-{n}.csv": f"source_file,n\nmine,{n}\n" for n in (1, 2)})
    assert bucket.refresh() == ([], False)
    row = bucket.query("SELECT * FROM nums ORDER BY n")[0]
    assert row == ["mine", 1, "nums-1.csv"]


def test_a_pdf_waits_for_a_person(bucket, tmp_path):
    bucket.put({"q/report.pdf": b"%PDF-1.4 x", "a.csv": "a\n1\n"})
    bucket.refresh()
    settings = S3Bucket(**bucket.settings)
    [waiting] = bucket.about()["pdfs"]
    assert (waiting["key"], waiting["checked"]) == ("q/report.pdf", False)
    version = waiting["version"]
    bucket.store.pdf(settings, "q/report.pdf", tmp_path / "x.pdf", MB)
    assert (tmp_path / "x.pdf").read_bytes() == b"%PDF-1.4 x"
    approved = tmp_path / "approved.json"
    table = {"name": "costs", "columns": ["shop", "cost"], "rows": [["A", "5"]]}
    approved.write_text(json.dumps({"tables": [table]}))
    bucket.store.add_checked("q/report.pdf", version, approved, bucket.name)
    assert bucket.tables() == ["a", "costs"]
    bucket.refresh()
    assert bucket.query("SELECT * FROM costs") == [["A", 5]]

    # A newer one has to be checked again. Its old tables stay until then.
    bucket.put({"q/report.pdf": b"%PDF-1.4 new"})
    bucket.refresh()
    assert bucket.about()["pdfs"][0]["checked"] is False
    assert bucket.tables() == ["a", "costs"]
    with pytest.raises(ConfigurationError, match="has changed"):
        bucket.store.add_checked("q/report.pdf", version, approved, bucket.name)
    for key in ("a.csv", "nothing.pdf"):
        with pytest.raises(ConfigurationError, match="no such PDF"):
            bucket.store.pdf(settings, key, tmp_path / "y.pdf", MB)


# --- Dates and numbers in a series ----------------------------------------------------


def days(bucket, table="visits"):
    rows = bucket.query(
        f"SELECT CAST(day AS VARCHAR) FROM {table} ORDER BY source_file"
    )
    return [day for [day] in rows]


def test_one_file_tells_the_order_of_all_dates(bucket):
    bucket.put(
        {
            "visits-1.csv": "day,n\n02/03/2026,1\n",
            "visits-2.csv": "day,n\n02/14/2026,1\n",
            "visits-3.csv.gz": gzip.compress(b"day,n\n04/05/2026,1\n"),
        }
    )
    assert bucket.refresh() == ([], False)
    assert days(bucket) == ["2026-02-03", "2026-02-14", "2026-04-05"]
    assert bucket.about()["tables"][0]["note"] == ""


def test_a_later_file_tells_the_order_of_earlier_ones(bucket, monkeypatch):
    bucket.put({"visits-1.csv": "day,n\n02/03/2026,1\n"})
    bucket.refresh()
    [table] = bucket.about()["tables"]
    assert "They were read as day first (31/12/2026)" in table["note"]
    bucket.put({"visits-2.csv": "day,n\n02/14/2026,1\n"})
    bucket.refresh()
    assert days(bucket) == ["2026-02-03", "2026-02-14"]

    fetched = []
    fetch = BucketClient.fetch
    monkeypatch.setattr(
        BucketClient, "fetch", lambda s, f, t: (fetched.append(f.key), fetch(s, f, t))
    )
    bucket.refresh()
    assert not fetched


def test_one_file_tells_the_order_of_all_times(bucket):
    bucket.put(
        {
            "visits-1.csv": "day,n\n02/03/2026 10:11:12,1\n",
            "visits-2.csv": "day,n\n02/14/2026 10:11:12,1\n",
        }
    )
    assert bucket.refresh() == ([], False)
    assert days(bucket) == ["2026-02-03 10:11:12", "2026-02-14 10:11:12"]


def test_the_order_is_kept_when_the_file_that_told_it_is_gone(bucket):
    bucket.put(
        {
            "visits-1.csv": "day,n\n02/03/2026,1\n",
            "visits-2.csv": "day,n\n02/14/2026,1\n",
        }
    )
    bucket.refresh()
    bucket.server.delete(bucket.name, "visits-2.csv")
    bucket.put({"visits-3.csv": "day,n\n04/05/2026,1\n"})
    assert bucket.refresh() == ([], False)
    assert days(bucket) == ["2026-02-03", "2026-04-05"]


def test_files_that_are_day_first_stay_so(bucket):
    bucket.put(
        {
            "visits-1.csv": "day,n\n02/03/2026,1\n",
            "visits-2.csv": "day,n\n14/02/2026,1\n",
        }
    )
    bucket.refresh()
    assert days(bucket) == ["2026-03-02", "2026-02-14"]


def test_files_that_contradict_each_other(bucket):
    bucket.put(
        {
            "visits-1.csv": "day,n\n02/14/2026,1\n",
            "visits-2.csv": "day,n\n15/02/2026,1\n",
            "visits-3.csv": "day,n\n02/03/2026,1\n",
        }
    )
    assert bucket.refresh() == ([], False)
    assert days(bucket)[:2] == ["2026-02-14", "2026-02-15"]
    assert "whether the day or the month" in bucket.about()["tables"][0]["note"]


def test_one_file_tells_how_all_numbers_are_written(bucket):
    bucket.put(
        {
            "sold-1.csv": "item;amount\nA;1.234\n",
            "sold-2.csv": "item;amount\nA;1.234,50\n",
            "sold-3.csv": "item;amount\nA;7\n",
            "size-1.csv": "id,size\nA,1.234\n",
            "size-2.csv": "id,size\nA,1.5\n",
        }
    )
    assert bucket.refresh() == ([], False)
    amounts = bucket.query("SELECT amount FROM sold ORDER BY source_file")
    assert amounts == [[1234], [1234.5], [7]]
    assert bucket.query("SELECT size FROM size ORDER BY source_file") == [
        [1.234],
        [1.5],
    ]


def test_other_series_are_left_alone(bucket):
    bucket.put(
        {
            "visits-1.csv": "day,n\n02/14/2026,1\n",
            "visits-2.csv": "day,n\n02/03/2026,1\n",
            "orders-1.csv": "day,n\n02/03/2026,1\n",
            "orders-2.csv": "day,n\n14/03/2026,1\n",
        }
    )
    bucket.refresh()
    assert days(bucket) == ["2026-02-14", "2026-02-03"]
    assert days(bucket, "orders") == ["2026-03-02", "2026-03-14"]


def test_reading_a_series_again_can_wait_for_the_next_turn(bucket, monkeypatch):
    bucket.put(
        {
            "visits-1.csv": "day,n\n02/03/2026,1\n",
            "visits-2.csv": "day,n\n02/14/2026,1\n",
        }
    )
    fetch, calls = S3Store._fetch, []

    def without_time_for_more(store, client, waiting, state, most, deadline, *told):
        calls.append(len(waiting))
        if told and len(calls) == 2:
            deadline = 0
        return fetch(store, client, waiting, state, most, deadline, *told)

    monkeypatch.setattr(S3Store, "_fetch", without_time_for_more)
    problems, more = bucket.refresh()
    assert more and "1 of 2 to go" in problems[0]
    assert bucket.tables() == []  # nothing wrong is ever shown
    assert bucket.refresh() == ([], False)
    assert days(bucket) == ["2026-02-03", "2026-02-14"]


def test_files_read_by_an_older_datalyst_are_read_again(bucket):
    bucket.put({f"visits-{n}.csv": "day,n\n02/03/2026,1\n" for n in (1, 2)})
    bucket.put({"book.xlsx": workbook({"Orders": ORDERS})})
    bucket.refresh()
    state = bucket.store.state()
    for file in state["files"].values():
        for part in file["parts"]:
            del part["writing"], part["told"]
    bucket.store._write_state(state)
    bucket.put({"visits-3.csv": "day,n\n02/14/2026,1\n"})
    assert bucket.refresh() == ([], False)
    assert days(bucket) == ["2026-02-03", "2026-02-03", "2026-02-14"]


def two_tables(amount):
    """A sheet with a table of orders, and a smaller one below it."""
    orders = [["region", "city", "amount"], ["N", "Oslo", amount], ["S", "Rome", 1]]
    return workbook(
        {"Sheet1": [*orders, [], ["item", "cost"], ["Rent", 7], ["Tea", 8]]}
    )


def test_a_series_of_workbooks_with_two_tables(bucket):
    bucket.put({f"sales-2026-0{n}.xlsx": two_tables(n * 10) for n in (1, 2)})
    assert bucket.refresh() == ([], False)
    assert bucket.tables() == ["sales", "sales_2"]
    assert bucket.query("SELECT sum(amount) FROM sales") == [[32]]
    assert bucket.query("SELECT sum(cost) FROM sales_2") == [[30]]


def test_workbooks_read_by_an_older_datalyst_are_read_again(bucket, monkeypatch):
    """Otherwise a series would have the old columns from one file, and the new ones
    from the next."""
    monkeypatch.setattr(parts_folder, "EXCEL_READING", 1)
    bucket.put({"sales-2026-01.xlsx": two_tables(10)})
    bucket.refresh()
    before = bucket.store.state()["files"]["sales-2026-01.xlsx"]["parts"]
    monkeypatch.undo()
    assert bucket.refresh() == ([], False)
    after = bucket.store.state()["files"]["sales-2026-01.xlsx"]["parts"]
    assert [part["reading"] for part in before + after] == [1, 1, 2, 2]
    fetched = []
    monkeypatch.setattr(
        BucketClient, "fetch", lambda _, file, path: fetched.append(file.key)
    )
    assert bucket.refresh() == ([], False) and fetched == []


# --- When it can't be read ------------------------------------------------------------


def test_why_a_bucket_is_not_read(bucket, monkeypatch):
    with pytest.raises(ConfigurationError, match="no bucket called 'nothing-here'"):
        bucket.refresh(bucket="nothing-here")
    with pytest.raises(ConfigurationError, match="can't be reached"):
        bucket.refresh(endpoint="http://127.0.0.1:9")
    monkeypatch.setattr(readable_files, "MOST_FILES", 1)
    bucket.put({"a.csv": "a\n1\n", "b.csv": "a\n1\n"})
    with pytest.raises(ConfigurationError, match="Choose a folder"):
        bucket.refresh()


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"secret_key": None}, "secret key"),
        ({"sign_in": "server"}, "own sign-in is for Amazon"),
        ({"endpoint": "storage.example.com"}, "The endpoint is an address"),
        ({"endpoint": "https://x.example/bucket"}, "without the bucket"),
        ({"endpoint": "https://a:b@x.example"}, "The endpoint is an address"),
        ({"bucket": "a/b"}, "pattern"),
    ],
)
def test_settings_that_can_not_work(change, why):
    good = {"bucket": "acme", "endpoint": "https://x.example", **KEYS}
    S3Bucket(**good)
    with pytest.raises(ValueError, match=why):
        S3Bucket(**{**good, **change})


def test_the_secret_key_is_never_shown():
    shown = describe(
        ConnectionSettings(url="s3://" + "a" * 32, s3=S3Bucket(bucket="acme", **KEYS))
    )
    assert shown["s3"]["has_secret_key"] is True and "test-secret" not in str(shown)


def test_after_a_change_the_old_folders_files_are_not_shown(bucket):
    bucket.put({"a/x.csv": "n\n1\n", "a/odd.parquet": "?", "b/y.csv": "n\n2\n"})
    bucket.refresh(folder="a")
    before = bucket.about(folder="a")
    assert before["fetched_at"] and before["problems"]
    assert not before["has_earlier_tables"]
    changed = bucket.about(folder="b")
    assert changed["fetched_at"] is None and changed["problems"] == []
    assert changed["has_earlier_tables"] and changed["tables"]
    bucket.refresh(folder="b")
    after = bucket.about(folder="b")
    assert [t["table"] for t in after["tables"]] == ["y"]
    assert after["fetched_at"] and not after["has_earlier_tables"]
