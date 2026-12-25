import pytest

from datalyst.catalog import SchemaCatalog
from datalyst.core.exceptions import ConfigurationError, NotFoundError
from datalyst.core.models import (
    Column,
    DataSchema,
    ForeignKey,
    LLMDataPolicy,
    SourceAccess,
    SourceStatus,
    Table,
    TableRef,
)
from datalyst.sync import SourceSynchronizer

pytestmark = pytest.mark.integration

URL = "postgresql://ro:topsecret@db.internal:5432/sales"


def add(metastore, name="sales", **kwargs):
    return metastore.sources.create(name, "postgresql", URL, **kwargs)


def test_migrations_are_idempotent(metastore):
    assert metastore.migrate() == []
    assert metastore.pending_migrations() == []


def test_create_and_read_source(metastore):
    created = add(
        metastore, include_schemas=["public"], llm_data_policy=LLMDataPolicy.STATS
    )

    fetched = metastore.sources.get_by_name("sales")
    assert fetched == created
    assert fetched.include_schemas == ["public"]
    assert fetched.llm_data_policy == LLMDataPolicy.STATS
    assert fetched.status == SourceStatus.NEW
    assert metastore.sources.connection_url(created.id) == URL


def test_duplicate_and_invalid_names_are_rejected(metastore):
    add(metastore)

    with pytest.raises(ConfigurationError, match="exists"):
        add(metastore)
    with pytest.raises(ConfigurationError):
        add(metastore, name="Bad Name!")


def test_update_and_delete_source(metastore):
    source = add(metastore)

    updated = metastore.sources.update(source.id, sync_interval_seconds=600)
    assert updated.sync_interval_seconds == 600
    with pytest.raises(ConfigurationError):
        metastore.sources.update(source.id, name="other")

    metastore.sources.delete(source.id)
    with pytest.raises(NotFoundError):
        metastore.sources.get(source.id)


def test_source_access_is_open_or_limited_to_picked_users(metastore):
    source = add(metastore)
    other = add(metastore, name="hr")
    user = metastore.users.create("u@x.io", "hash")

    assert metastore.sources.access(source.id) == SourceAccess()
    assert metastore.sources.usable_by(user.id) == {source.id, other.id}

    metastore.sources.set_access(other.id, False, [])
    assert metastore.sources.usable_by(user.id) == {source.id}

    metastore.sources.set_access(other.id, False, [user.id, user.id])
    assert metastore.sources.access(other.id) == SourceAccess(
        open_to_all=False, user_ids=[user.id]
    )
    assert metastore.sources.usable_by(user.id) == {source.id, other.id}

    with pytest.raises(NotFoundError):
        metastore.sources.set_access(other.id, False, [9999])


def test_signing_key_is_created_once(metastore):
    key = metastore.signing_key()

    assert len(key) == 64
    assert metastore.signing_key() == key


def shop(*, with_orders=True, extra_column=False):
    customers = Table(
        schema_name="public",
        name="customers",
        description="People",
        columns=[
            Column(name="id", data_type="integer"),
            Column(name="country", data_type="text", sample_values=["UK", "India"]),
            *([Column(name="tier", data_type="text")] if extra_column else []),
        ],
        primary_key=["id"],
    )
    orders = Table(
        schema_name="public",
        name="orders",
        columns=[
            Column(name="id", data_type="integer"),
            Column(name="customer_id", data_type="integer", nullable=False),
        ],
        primary_key=["id"],
        foreign_keys=[
            ForeignKey(
                column="customer_id",
                references_table="public.customers",
                references_column="id",
            )
        ],
    )
    return DataSchema(tables=[customers, *([orders] if with_orders else [])])


def apply(metastore, source_id, schema, fingerprint="v1"):
    fingerprints = {table.ref: fingerprint for table in schema.tables}
    return metastore.catalog.apply_tables(source_id, schema.tables, fingerprints)


def test_catalog_round_trip(metastore):
    source = add(metastore)

    summary = apply(metastore, source.id, shop())

    assert summary.added == ["public.customers", "public.orders"]
    assert metastore.catalog.load_schema(source.id) == shop()
    assert metastore.catalog.version(source.id) == 1
    assert set(metastore.catalog.fingerprints(source.id).values()) == {"v1"}


def test_unchanged_tables_do_not_bump_the_version(metastore):
    source = add(metastore)
    apply(metastore, source.id, shop())

    summary = apply(metastore, source.id, shop())

    assert not summary.changed
    assert metastore.catalog.version(source.id) == 1


def test_column_changes_are_recorded_and_descriptions_go_stale(metastore):
    source = add(metastore)
    apply(metastore, source.id, shop())
    with metastore.pool.connection() as conn:
        conn.execute(
            "UPDATE catalog_tables SET description = 'x', description_status = 'approved',"
            " description_origin = 'human' WHERE name = 'customers'"
        )

    changed = shop(extra_column=True)
    fingerprints = {
        t.ref: "v2" if t.name == "customers" else "v1" for t in changed.tables
    }
    summary = metastore.catalog.apply_tables(source.id, changed.tables, fingerprints)

    assert summary.altered == ["public.customers"]
    assert summary.added == []
    with metastore.pool.connection() as conn:
        change = conn.execute(
            "SELECT table_name, change, details FROM schema_changes ORDER BY id DESC"
        ).fetchone()
        status = conn.execute(
            "SELECT description_status FROM catalog_tables WHERE name = 'customers'"
        ).fetchone()
    assert change == {
        "table_name": "customers",
        "change": "altered",
        "details": {"added": ["tier"]},
    }
    assert status["description_status"] == "stale"
    assert metastore.catalog.version(source.id) == 2


def test_remove_and_restore_tables(metastore):
    source = add(metastore)
    apply(metastore, source.id, shop())

    removed = metastore.catalog.remove_tables(
        source.id, [TableRef(schema_name="public", name="orders")]
    )
    assert removed == ["public.orders"]
    assert [t.name for t in metastore.catalog.load_schema(source.id).tables] == [
        "customers"
    ]
    assert (
        metastore.catalog.remove_tables(
            source.id, [TableRef(schema_name="public", name="orders")]
        )
        == []
    )

    summary = apply(metastore, source.id, shop())
    assert summary.added == ["public.orders"]
    assert metastore.catalog.load_schema(source.id) == shop()


def test_catalogs_are_isolated_per_source(metastore):
    sales, crm = add(metastore), add(metastore, name="crm")
    apply(metastore, sales.id, shop())

    assert metastore.catalog.load_schema(crm.id).tables == []


def test_schema_catalog_syncs_real_database_into_metastore(
    metastore, datasource, database_url
):
    source = metastore.sources.create("shop", "postgresql", database_url)
    synchronizer = SourceSynchronizer(
        metastore.catalog, metastore.sources, source.id, datasource
    )
    catalog = SchemaCatalog(metastore.catalog, source.id, synchronizer)

    schema = catalog.get()

    orders = schema.get_table("public.orders")
    assert {t.qualified_name for t in schema.tables} >= {
        "public.customers",
        "public.orders",
        "public.order_items",
        "public.products",
    }
    assert orders.description == "One row per checkout by a customer"
    assert any(fk.references_table == "public.customers" for fk in orders.foreign_keys)
    assert schema == datasource.get_schema()
    assert not catalog.sync().changed


def test_first_admin_is_created_once(metastore):
    assert not metastore.users.exist()

    admin = metastore.users.create_first_admin("first@example.com", "hash", "First")

    assert admin.role.value == "admin"
    assert metastore.users.exist()
    with pytest.raises(ConfigurationError, match="already set up"):
        metastore.users.create_first_admin("second@example.com", "hash")


def test_logs_and_spans_with_nul_characters_are_stored(metastore):
    from datetime import UTC, datetime

    from datalyst.core.models import LogEntry, SpanRecord

    now = datetime.now(UTC)
    metastore.traces.save_spans(
        [
            SpanRecord(
                trace_id="t" * 32,
                span_id="s" * 16,
                name="query\x00",
                service="test",
                status_message="bad\x00byte",
                started_at=now,
                duration_ms=1,
                attributes={"db.query.text": "SELECT '\x00'", "k\x00": ["a\x00"]},
            )
        ]
    )
    metastore.traces.save_logs(
        [
            LogEntry(
                created_at=now,
                level="INFO",
                logger="driver",
                message="sent \x00 bytes",
                service="test",
                trace_id="t" * 32,
                span_id="s" * 16,
            )
        ]
    )
    with metastore.pool.connection() as conn:
        message = conn.execute(
            "SELECT message FROM log_records WHERE logger = 'driver'"
        ).fetchone()["message"]
        attributes = conn.execute(
            "SELECT attributes FROM spans WHERE span_id = %s", ("s" * 16,)
        ).fetchone()["attributes"]
    assert message == "sent  bytes"
    assert attributes == {"db.query.text": "SELECT ''", "k": ["a"]}


def test_hidden_nul_characters_are_dropped_wherever_text_is_kept(metastore_url):
    from psycopg.types.json import Jsonb

    from datalyst.metastore.pool import create_pool

    pool = create_pool(metastore_url)
    try:
        with pool.connection() as conn:
            row = conn.execute(
                "SELECT %s::text AS a, %s::text[] AS b, %s::jsonb AS c",
                ("x\x00y", ["\x00z", "ok"], Jsonb({"k\x00": ["v\x00", 1]})),
            ).fetchone()
        assert row == {"a": "xy", "b": ["z", "ok"], "c": {"k": ["v", 1]}}
    finally:
        pool.close()
