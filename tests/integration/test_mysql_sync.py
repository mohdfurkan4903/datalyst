import pytest

from datalyst.agent import AnalystAgent
from datalyst.catalog import SchemaCatalog
from datalyst.catalog.query_tables import catalog_problems, tables_in_sql
from datalyst.config import Settings
from datalyst.core.models import JobStatus, SourceStatus
from datalyst.sync import DataSourceProvider, JobContext, SourceSynchronizer, SyncWorker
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
    worker = SyncWorker(context, worker_id="mysql-test")
    yield worker
    worker.close()


def test_a_mysql_source_is_synced_profiled_and_linked(metastore, worker, mysql_shop):
    db = mysql_shop["database"]
    source = metastore.sources.create("shop-mysql", "mysql", mysql_shop["read_only"])

    worker.drain()
    run_delayed_jobs(metastore, worker)

    jobs = metastore.jobs.recent(source.id, 100)
    assert not [j for j in jobs if j.status == JobStatus.FAILED]
    assert metastore.sources.get(source.id).status == SourceStatus.READY
    schema = metastore.catalog.load_schema(source.id)
    assert {t.qualified_name for t in schema.tables} >= {
        f"{db}.customers",
        f"{db}.orders",
        f"{db}.order_items",
        f"{db}.products",
    }
    orders = schema.get_table(f"{db}.orders")
    status = next(c for c in orders.columns if c.name == "status")
    assert {v.value for v in status.profile.top_values} == {
        "pending",
        "paid",
        "shipped",
        "cancelled",
    }
    relationships = metastore.catalog.relationships(source.id)
    # A declared key, and one that has to be inferred from names and values.
    for child in ("orders.customer_id", "visits.customer_id"):
        assert any(
            r["child"].endswith(child) and r["parent"].endswith("customers.id")
            for r in relationships
        ), child
    visits = next(r for r in relationships if r["child"].endswith("visits.customer_id"))
    assert visits["origin"] == "inferred"


def test_catalog_checks_read_backtick_queries(metastore, worker, mysql_shop):
    db = mysql_shop["database"]
    source = metastore.sources.create("shop-mysql", "mysql", mysql_shop["read_only"])
    worker.drain()
    schema = metastore.catalog.load_schema(source.id)

    query = f"SELECT `o`.`status` FROM `{db}`.`orders` AS `o` JOIN `customers` c ON c.id = o.customer_id"

    assert tables_in_sql(query, schema, "mysql", db) == [
        f"{db}.orders",
        f"{db}.customers",
    ]
    assert catalog_problems(query, schema, "mysql", db) == []
    problems = catalog_problems("SELECT `nope` FROM `orders`", schema, "mysql", db)
    assert problems and "nope" in problems[0]


def test_a_column_that_was_dropped_is_noticed_while_answering(
    metastore, mysql_shop, mysql_source
):
    change = mysql_shop["admin"].cursor()
    change.execute("CREATE TABLE probe (id int PRIMARY KEY, note text)")
    try:
        source = metastore.sources.create("changed", "mysql", mysql_shop["read_only"])
        synchronizer = SourceSynchronizer(
            metastore.catalog, metastore.sources, source.id, mysql_source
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
        agent = AnalystAgent(llm, mysql_source, healer=read_again)
        state = agent.run("notes?", catalog.get())
        assert state["healed"] and state["result"] is not None
    finally:
        change.execute("DROP TABLE probe")
