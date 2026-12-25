import pytest

from datalyst.agent import AnalystAgent
from datalyst.catalog import SchemaCatalog
from datalyst.catalog.query_tables import catalog_problems, tables_in_sql
from datalyst.config import Settings
from datalyst.core.models import JobStatus, SourceStatus
from datalyst.sync import (
    DataSourceProvider,
    JobContext,
    SourceSynchronizer,
    SyncWorker,
    check_source_request,
)
from tests.unit.fakes import fake_llm, sql_reply

pytestmark = pytest.mark.integration


def run_delayed_jobs(metastore, worker):
    """Relationship inference waits a while after the last sync; run it now."""
    with metastore.pool.connection() as conn:
        conn.execute("UPDATE sync_jobs SET run_after = now()")
    worker.drain()


@pytest.fixture
def worker(metastore):
    context = JobContext(metastore, DataSourceProvider(Settings(), metastore), 200)
    worker = SyncWorker(context, worker_id="sqlserver-test")
    yield worker
    worker.close()


@pytest.fixture
def synced(metastore, worker, sqlserver_shop):
    source = metastore.sources.create(
        "shop-sqlserver", "sqlserver", sqlserver_shop["read_only"]
    )
    worker.drain()
    run_delayed_jobs(metastore, worker)
    return source


def test_a_sql_server_source_is_synced_profiled_and_linked(metastore, synced):
    jobs = metastore.jobs.recent(synced.id, 100)
    assert not [j for j in jobs if j.status == JobStatus.FAILED], [
        (j.kind, j.error) for j in jobs if j.status == JobStatus.FAILED
    ]
    assert metastore.sources.get(synced.id).status == SourceStatus.READY
    schema = metastore.catalog.load_schema(synced.id)
    assert {t.qualified_name for t in schema.tables} >= {
        "dbo.customers",
        "dbo.orders",
        "dbo.order_items",
        "dbo.products",
        "sales ops.targets",
    }
    status = next(
        c for c in schema.get_table("dbo.orders").columns if c.name == "status"
    )
    assert {v.value for v in status.profile.top_values} == {
        "pending",
        "paid",
        "shipped",
        "cancelled",
    }
    relationships = metastore.catalog.relationships(synced.id)
    for child in ("orders.customer_id", "visits.customer_id"):
        assert any(
            r["child"].endswith(child) and r["parent"].endswith("customers.id")
            for r in relationships
        ), child
    visits = next(r for r in relationships if r["child"].endswith("visits.customer_id"))
    assert visits["origin"] == "inferred"


def test_catalog_checks_read_bracketed_t_sql(metastore, synced):
    schema = metastore.catalog.load_schema(synced.id)
    query = (
        "SELECT TOP (10) [o].[status] FROM [dbo].[orders] AS [o] "
        "JOIN customers c ON c.id = o.customer_id "
        "JOIN [sales ops].[targets] t ON t.country = c.country"
    )

    assert tables_in_sql(query, schema, "tsql", "dbo") == [
        "dbo.orders",
        "dbo.customers",
        "sales ops.targets",
    ]
    assert catalog_problems(query, schema, "tsql", "dbo") == []
    problems = catalog_problems("SELECT [nope] FROM [orders]", schema, "tsql", "dbo")
    assert problems and "nope" in problems[0]


def test_a_schema_change_is_picked_up(metastore, worker, synced, sqlserver_shop):
    admin = sqlserver_shop["admin"].cursor()
    admin.execute("CREATE TABLE dbo.returns (id int PRIMARY KEY, order_id int)")
    try:
        metastore.jobs.enqueue(check_source_request(synced.id))
        worker.drain()
        schema = metastore.catalog.load_schema(synced.id)
        assert "dbo.returns" in {t.qualified_name for t in schema.tables}
    finally:
        admin.execute("DROP TABLE dbo.returns")


def test_a_column_that_was_dropped_is_noticed_while_answering(
    metastore, sqlserver_shop, sqlserver_source
):
    change = sqlserver_shop["admin"].cursor()
    change.execute("CREATE TABLE probe (id int PRIMARY KEY, note varchar(20))")
    try:
        source = metastore.sources.create(
            "changed", "sqlserver", sqlserver_shop["read_only"]
        )
        synchronizer = SourceSynchronizer(
            metastore.catalog, metastore.sources, source.id, sqlserver_source
        )
        catalog = SchemaCatalog(metastore.catalog, source.id, synchronizer)
        catalog.get()
        change.execute("ALTER TABLE probe DROP COLUMN note")

        def read_again(_tables):
            synchronizer.sync_now()
            return catalog.get()

        llm = fake_llm(
            sql_reply("SELECT note FROM probe"), sql_reply("SELECT id FROM probe")
        )
        agent = AnalystAgent(llm, sqlserver_source, healer=read_again)
        state = agent.run("notes?", catalog.get())
        assert state["healed"] and state["result"] is not None
    finally:
        change.execute("DROP TABLE probe")
