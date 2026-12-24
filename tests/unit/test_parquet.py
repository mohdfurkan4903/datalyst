"""Uploaded Parquet files: types kept where Datalyst can use them, converted
where it can't, and clear errors for files that aren't usable."""

import json
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from datalyst.connectors.files import FilesDataSource, FileStore
from datalyst.connectors.files import parquet as parquet_module
from datalyst.connectors.files.file_types import supported_suffixes
from datalyst.connectors.files.parquet import import_parquet, parquet_table_name
from datalyst.core.exceptions import ConfigurationError
from datalyst.core.models import ColumnRef, QueryResult, TableRef


@pytest.fixture
def store(tmp_path):
    return FileStore.create(tmp_path / "files")


def save(tmp_path, table, name="data.parquet", **options):
    path = tmp_path / name
    pq.write_table(table, path, **options)
    return path


def read(store, query):
    with FilesDataSource(store.url, store.directory.parent) as source:
        return source.execute(query)


def types(store, table):
    with FilesDataSource(store.url, store.directory.parent) as source:
        return {
            c.name: c.data_type
            for t in source.describe_tables()
            if t.name == table
            for c in t.columns
        }


ORDERS = pa.table(
    {
        "Order ID": pa.array([1, 2, 3], pa.int64()),
        "Customer": ["Ann", "Bob", None],
        "Total ($)": pa.array(
            [Decimal("10.50"), Decimal("20.00"), Decimal("7.25")], pa.decimal128(12, 2)
        ),
        "Placed On": pa.array([date(2024, 1, 5), date(2024, 2, 11), None]),
        "Paid?": [True, False, None],
        "Zip": ["02134", "10001", "94105"],
    }
)


def test_parquet_is_a_supported_upload():
    assert {".parquet", ".parq", ".pq"} <= supported_suffixes()


def test_a_parquet_file_becomes_a_table_with_its_types(tmp_path, store):
    imported = store.add(save(tmp_path, ORDERS), "Sales 2024.parquet")

    assert [(t.name, t.rows) for t in imported] == [("sales_2024", 3)]
    assert imported[0].columns == [
        "order_id",
        "customer",
        "total",
        "placed_on",
        "paid",
        "zip",
    ]
    assert types(store, "sales_2024") == {
        "order_id": "BIGINT",
        "customer": "VARCHAR",
        "total": "DECIMAL(12,2)",
        "placed_on": "DATE",
        "paid": "BOOLEAN",
        "zip": "VARCHAR",
    }
    result = read(store, "SELECT customer, total, zip FROM sales_2024 ORDER BY 1")
    assert result.rows == [
        ["Ann", Decimal("10.50"), "02134"],
        ["Bob", Decimal("20.00"), "10001"],
        [None, Decimal("7.25"), "94105"],
    ]


@pytest.mark.parametrize(
    ("filename", "table"),
    [
        ("orders.parquet", "orders"),
        ("ORDERS.PARQUET", "orders"),
        ("orders.pq", "orders"),
        ("orders.parq", "orders"),
        ("orders.snappy.parquet", "orders"),
        ("orders.gz.parquet", "orders"),
        ("part-00000-1f2e.zstd.parquet", "part_00000_1f2e"),
        ("2024 sales.parquet", "t_2024_sales"),
        ("v1.2.parquet", "v1_2"),
    ],
)
def test_table_names_come_from_the_file_name(tmp_path, store, filename, table):
    assert parquet_table_name(filename) == table
    assert store.add(save(tmp_path, ORDERS), filename)[0].name == table


@pytest.mark.parametrize(
    "compression", ["NONE", "SNAPPY", "GZIP", "ZSTD", "BROTLI", "LZ4"]
)
def test_every_common_compression_is_read(tmp_path, store, compression):
    path = save(tmp_path, ORDERS, compression=compression)
    assert store.add(path, "orders.parquet")[0].rows == 3


def test_awkward_column_names_are_cleaned_and_kept_unique(tmp_path, store):
    table = pa.table(
        [pa.array([1]), pa.array([2]), pa.array([3]), pa.array([4]), pa.array([5])],
        names=["Amount", "amount", "Amount", "", "Prix (€) / unité"],
    )
    columns = store.add(save(tmp_path, table), "odd.parquet")[0].columns

    assert len(set(columns)) == 5
    assert columns[0] == "amount"
    assert all(c.isidentifier() and c == c.lower() for c in columns)
    assert read(store, f"SELECT {', '.join(columns)} FROM odd").rows == [
        [1, 2, 3, 4, 5]
    ]


def test_nested_values_become_json_text_that_can_still_be_queried(tmp_path, store):
    table = pa.table(
        {
            "id": [1, 2, 3],
            "tags": pa.array([["red", "big"], [], None], pa.list_(pa.string())),
            "address": pa.array(
                [{"city": "Pune", "zip": "02134"}, None, {"city": "Oslo", "zip": None}]
            ),
            "attrs": pa.array(
                [[("size", "L")], None, []], pa.map_(pa.string(), pa.string())
            ),
            "matrix": pa.array(
                [[[1, 2], [3]], None, [[]]], pa.list_(pa.list_(pa.int64()))
            ),
            "fixed": pa.array([[1, 2], [3, 4], None], pa.list_(pa.int32(), 2)),
        }
    )
    store.add(save(tmp_path, table), "nested.parquet")

    assert set(types(store, "nested").values()) == {"BIGINT", "VARCHAR"}
    rows = read(
        store, "SELECT tags, address, attrs, matrix, fixed FROM nested ORDER BY id"
    )
    assert [json.loads(v) if v else None for v in rows.rows[0]] == [
        ["red", "big"],
        {"city": "Pune", "zip": "02134"},
        {"size": "L"},
        [[1, 2], [3]],
        [1, 2],
    ]
    assert rows.rows[1][0] == "[]"
    assert rows.rows[1][1] is None
    city = read(
        store,
        "SELECT json_extract_string(address, '$.city') AS city FROM nested ORDER BY id",
    )
    assert city.rows == [["Pune"], [None], ["Oslo"]]


def test_zoned_timestamps_are_stored_in_utc(tmp_path, store):
    india = timezone(timedelta(hours=5, minutes=30))
    table = pa.table(
        {
            "utc": pa.array(
                [datetime(2026, 1, 1, 12, tzinfo=UTC)], pa.timestamp("us", tz="UTC")
            ),
            "india": pa.array(
                [datetime(2026, 1, 1, 12, tzinfo=india)],
                pa.timestamp("ms", tz="Asia/Kolkata"),
            ),
        }
    )
    store.add(save(tmp_path, table), "times.parquet")

    assert types(store, "times") == {"utc": "TIMESTAMP", "india": "TIMESTAMP"}
    assert read(store, "SELECT utc, india FROM times").rows == [
        [datetime(2026, 1, 1, 12), datetime(2026, 1, 1, 6, 30)]
    ]


def test_zoned_timestamps_do_not_depend_on_the_servers_time_zone(
    tmp_path, store, monkeypatch
):
    import time as clock

    monkeypatch.setenv("TZ", "America/Los_Angeles")
    clock.tzset()
    try:
        table = pa.table(
            {
                "happened": pa.array(
                    [datetime(2026, 6, 1, 0, tzinfo=UTC)], pa.timestamp("us", tz="UTC")
                )
            }
        )
        store.add(save(tmp_path, table), "times.parquet")
    finally:
        monkeypatch.undo()
        clock.tzset()
    assert read(store, "SELECT happened FROM times").rows == [[datetime(2026, 6, 1, 0)]]


def test_every_timestamp_precision_becomes_a_plain_timestamp(tmp_path, store):
    moment = datetime(2024, 5, 6, 7, 8, 9, 123456)
    table = pa.table(
        {
            "seconds": pa.array([moment.replace(microsecond=0)], pa.timestamp("s")),
            "millis": pa.array(
                [moment.replace(microsecond=123000)], pa.timestamp("ms")
            ),
            "micros": pa.array([moment], pa.timestamp("us")),
            "nanos": pa.array([moment], pa.timestamp("ns")),
            "day": pa.array([moment.date()], pa.date32()),
            "clock": pa.array([moment.time()], pa.time64("us")),
        }
    )
    store.add(save(tmp_path, table), "times.parquet")

    assert types(store, "times") == {
        "seconds": "TIMESTAMP",
        "millis": "TIMESTAMP",
        "micros": "TIMESTAMP",
        "nanos": "TIMESTAMP",
        "day": "DATE",
        "clock": "TIME",
    }
    assert read(store, "SELECT nanos, clock FROM times").rows == [
        [moment, time(7, 8, 9, 123456)]
    ]


def test_legacy_int96_timestamps_from_spark_and_impala(tmp_path, store):
    table = pa.table(
        {"happened": pa.array([datetime(2020, 2, 29, 23, 59)], pa.timestamp("ns"))}
    )
    path = save(tmp_path, table, use_deprecated_int96_timestamps=True)
    store.add(path, "legacy.parquet")

    assert types(store, "legacy") == {"happened": "TIMESTAMP"}
    assert read(store, "SELECT happened FROM legacy").rows == [
        [datetime(2020, 2, 29, 23, 59)]
    ]


def test_text_saved_as_binary_is_read_as_text_but_real_binary_stays_binary(
    tmp_path, store
):
    table = pa.table(
        {
            # Old Spark and Hive write strings as plain binary.
            "name": pa.array([b"Ann", "Zoë".encode(), None], pa.binary()),
            "photo": pa.array([b"\x89PNG\r\n\x1a\n", b"\x00\x01", None], pa.binary()),
            "bad_utf8": pa.array([b"ok", b"\xff\xfe", None], pa.binary()),
            "uuid": pa.array([bytes(range(16))] * 3, pa.binary(16)),
            "empty": pa.array([None, None, None], pa.binary()),
        }
    )
    store.add(save(tmp_path, table), "blobs.parquet")

    assert types(store, "blobs") == {
        "name": "VARCHAR",
        "photo": "BLOB",
        "bad_utf8": "BLOB",
        "uuid": "BLOB",
        "empty": "BLOB",
    }
    assert read(store, "SELECT name FROM blobs").rows == [["Ann"], ["Zoë"], [None]]


def test_columns_with_no_values_and_unusual_types_become_text(tmp_path, store):
    table = pa.table(
        {
            "id": [1, 2],
            "nothing": pa.array([None, None], pa.null()),
            "status": pa.array(["new", "paid"]).dictionary_encode(),
            "half": pa.array([1.5, None], pa.float16()),
        }
    )
    store.add(save(tmp_path, table), "odd.parquet")

    found = types(store, "odd")
    assert found["nothing"] == "VARCHAR"
    assert found["status"] == "VARCHAR"
    assert read(store, "SELECT status, nothing FROM odd ORDER BY id").rows == [
        ["new", None],
        ["paid", None],
    ]


def test_extreme_numbers_survive_and_results_stay_valid_json(tmp_path, store):
    table = pa.table(
        {
            "big": pa.array([2**64 - 1, 0], pa.uint64()),
            "money": pa.array(
                [Decimal("12345678901234567890123456.123456789012"), Decimal(0)],
                pa.decimal128(38, 12),
            ),
            "ratio": [float("nan"), float("inf")],
            "seconds": pa.array([timedelta(seconds=90), None], pa.duration("s")),
        }
    )
    store.add(save(tmp_path, table), "numbers.parquet")

    result = read(
        store, "SELECT big, money, ratio, seconds FROM numbers ORDER BY big DESC"
    )
    assert result.rows[0][0] == 2**64 - 1
    assert result.rows[0][1] == Decimal("12345678901234567890123456.123456789012")
    encoded = json.loads(
        QueryResult.model_validate(result.model_dump()).model_dump_json()
    )
    assert encoded["rows"][0][0] == 2**64 - 1
    assert encoded["rows"][0][2] == "NaN"  # not valid JSON as a number


def test_many_row_groups_and_rows_are_all_imported(tmp_path, store):
    rows = 250_000
    table = pa.table(
        {
            "id": pa.array(range(rows), pa.int64()),
            "group": pa.array([f"g{i % 7}" for i in range(rows)]),
        }
    )
    path = save(tmp_path, table, row_group_size=10_000)
    assert pq.ParquetFile(path).num_row_groups == 25

    assert store.add(path, "big.parquet")[0].rows == rows
    assert read(store, "SELECT COUNT(DISTINCT id), MAX(id) FROM big").rows == [
        [rows, rows - 1]
    ]
    assert read(store, "SELECT id FROM big LIMIT 3").rows == [[0], [1], [2]]


def test_profiling_works_on_imported_parquet(tmp_path, store):
    store.add(save(tmp_path, ORDERS), "orders.parquet")
    with FilesDataSource(store.url, store.directory.parent) as source:
        table = TableRef(schema_name="main", name="orders")
        assert source.sample_rows(table, 2).row_count == 2
        top = source.top_values(ColumnRef(table=table, column="customer"))
        assert {v.value for v in top} == {"Ann", "Bob"}


def test_uploading_the_same_file_again_replaces_the_table(tmp_path, store):
    first = store.add(save(tmp_path, ORDERS), "orders.parquet")[0]
    smaller = ORDERS.slice(0, 1)
    second = store.add(save(tmp_path, smaller, "again.parquet"), "orders.parquet")[0]

    assert not first.replaced and second.replaced
    assert read(store, "SELECT COUNT(*) FROM orders").rows == [[1]]


def written(tmp_path, content, name="bad.parquet"):
    path = tmp_path / name
    path.write_bytes(content)
    return path


def good_bytes(tmp_path):
    return save(tmp_path, ORDERS, "good.parquet").read_bytes()


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (lambda _: b"", "is empty"),
        (lambda _: b"Order ID,Total\n1,2\n", "is not a Parquet file"),
        (lambda _: b"PK\x03\x04 a zip or xlsx", "is not a Parquet file"),
        (lambda t: good_bytes(t)[:-20], "is incomplete"),
        (lambda _: b"PAR1", "is incomplete"),
        (lambda _: b"PARE" + b"\x00" * 64 + b"PARE", "encrypted"),
        (lambda t: good_bytes(t)[:4] + b"\x00" * 40 + good_bytes(t)[-8:], "damaged"),
    ],
)
def test_unusable_files_get_a_clear_message_and_leave_nothing(
    tmp_path, store, content, message
):
    path = written(tmp_path, content(tmp_path))
    with pytest.raises(ConfigurationError, match=message):
        store.add(path, "bad.parquet")
    assert list(store.directory.glob("*")) == []


def test_a_file_with_no_rows_is_refused(tmp_path, store):
    with pytest.raises(ConfigurationError, match="no data rows"):
        store.add(save(tmp_path, ORDERS.slice(0, 0)), "empty.parquet")
    assert list(store.directory.glob("*")) == []


def test_a_file_with_no_columns_is_refused(tmp_path, store):
    with pytest.raises(ConfigurationError, match="no columns|Could not read"):
        store.add(save(tmp_path, pa.table({})), "nothing.parquet")
    assert list(store.directory.glob("*")) == []


def test_files_that_unpack_too_large_are_refused(tmp_path, store, monkeypatch):
    monkeypatch.setattr(parquet_module, "MAX_UNCOMPRESSED_BYTES", 100)
    with pytest.raises(ConfigurationError, match="unpacks to about"):
        # Here and not in a process of its own, where the limit isn't changed.
        import_parquet(save(tmp_path, ORDERS), "orders.parquet", store.directory)
    assert list(store.directory.glob("*")) == []
