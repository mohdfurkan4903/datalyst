import threading
import time
import uuid
from datetime import timedelta

import psycopg
import pytest

from datalyst.config import Settings
from datalyst.connectors.postgres import PostgresDataSource
from datalyst.core.models import JobRequest, JobStatus, SourceStatus
from datalyst.metastore import Metastore
from datalyst.sync import (
    CHECK_SOURCE,
    INFER_RELATIONSHIPS,
    SYNC_TABLES,
    DataSourceProvider,
    JobContext,
    SyncWorker,
    check_source_request,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def make_worker(metastore, metastore_url):
    workers = []

    def make(batch_size=200):
        settings = Settings()
        context = JobContext(
            metastore, DataSourceProvider(settings, metastore), batch_size
        )
        worker = SyncWorker(context, worker_id=f"test-{len(workers)}")
        workers.append(worker)
        return worker

    yield make
    for worker in workers:
        worker.close()


@pytest.fixture
def shop(metastore, database_url):
    return metastore.sources.create("shop", "postgresql", database_url)


def jobs_by_kind(metastore, source_id):
    jobs = metastore.jobs.recent(source_id, 100)
    return {
        kind: [j for j in jobs if j.kind == kind]
        for kind in (CHECK_SOURCE, SYNC_TABLES)
    }


def test_new_source_is_scheduled_and_synced(metastore, shop, make_worker):
    worker = make_worker(batch_size=3)

    processed = worker.drain()

    jobs = jobs_by_kind(metastore, shop.id)
    assert len(jobs[CHECK_SOURCE]) == 1
    assert len(jobs[SYNC_TABLES]) == 2
    assert processed >= 3
    for job in metastore.jobs.recent(shop.id, 100):
        expected = (
            JobStatus.QUEUED if job.kind == INFER_RELATIONSHIPS else JobStatus.DONE
        )
        assert job.status == expected, job.kind
    schema = metastore.catalog.load_schema(shop.id)
    assert {"customers", "orders", "order_items", "products"} <= {
        t.name for t in schema.tables
    }
    info = metastore.sources.get(shop.id)
    assert info.status == SourceStatus.READY
    assert info.catalog_version >= 1


def test_unchanged_source_only_runs_the_check(metastore, shop, make_worker):
    worker = make_worker()
    worker.drain()
    version = metastore.catalog.version(shop.id)

    metastore.jobs.enqueue(check_source_request(shop.id))
    assert worker.drain() == 1
    assert metastore.catalog.version(shop.id) == version


def test_alter_resyncs_only_the_changed_table(metastore, shop, make_worker, shop_admin):
    name = f"probe_{uuid.uuid4().hex[:8]}"
    shop_admin.execute(f"CREATE TABLE {name} (id int PRIMARY KEY)")
    try:
        worker = make_worker()
        worker.drain()

        shop_admin.execute(f"ALTER TABLE {name} ADD COLUMN note text")
        metastore.jobs.enqueue(check_source_request(shop.id))
        worker.drain()

        latest_sync = jobs_by_kind(metastore, shop.id)[SYNC_TABLES][0]
        assert [entry[1] for entry in latest_sync.payload["tables"]] == [name]
        table = metastore.catalog.load_schema(shop.id).get_table(f"public.{name}")
        assert [c.name for c in table.columns] == ["id", "note"]
        [change] = metastore.catalog.recent_changes(shop.id, 1)
        assert (change["table_name"], change["change"]) == (name, "altered")
        assert change["details"] == {"added": ["note"]}
    finally:
        shop_admin.execute(f"DROP TABLE IF EXISTS {name}")

    metastore.jobs.enqueue(check_source_request(shop.id))
    worker.drain()
    assert metastore.catalog.load_schema(shop.id).get_table(f"public.{name}") is None
    [change] = metastore.catalog.recent_changes(shop.id, 1)
    assert change["change"] == "removed"


def test_unreachable_source_is_marked_and_retried(metastore, make_worker, monkeypatch):
    # The pool keeps trying this long before it gives up.
    defaults = PostgresDataSource.__init__.__kwdefaults__
    monkeypatch.setitem(defaults, "connect_timeout_seconds", 1)
    broken = metastore.sources.create(
        "broken",
        "postgresql",
        "postgresql://nobody:x@localhost:1/none?connect_timeout=1",
    )
    worker = make_worker()

    worker.drain()

    info = metastore.sources.get(broken.id)
    assert info.status == SourceStatus.ERROR
    assert info.status_detail.startswith("The database can't be reached.")
    assert "refused" in info.status_detail
    [job] = metastore.jobs.recent(broken.id)
    assert job.status == JobStatus.QUEUED
    assert job.attempts == 1


def test_unknown_job_kind_fails_without_stopping_the_worker(
    metastore, shop, make_worker
):
    metastore.jobs.enqueue(
        JobRequest(source_id=shop.id, kind="nonsense", priority=1, max_attempts=1)
    )
    worker = make_worker()

    worker.drain()

    kinds = {j.kind: j.status for j in metastore.jobs.recent(shop.id, 100)}
    assert kinds["nonsense"] == JobStatus.FAILED
    assert kinds[CHECK_SOURCE] == JobStatus.DONE


def test_the_worker_outlives_an_outage_of_its_database(
    metastore, shop, make_worker, monkeypatch
):
    monkeypatch.setattr("datalyst.sync.worker.RETRY_AFTER_SECONDS", 0.01)
    worker, stop = make_worker(), threading.Event()
    claim, failures = metastore.jobs.claim, iter([psycopg.OperationalError("gone")] * 2)

    def flaky(worker_id):
        for error in failures:
            raise error
        job = claim(worker_id)
        if job is None:
            stop.set()
        return job

    monkeypatch.setattr(metastore.jobs, "claim", flaky)
    worker.run(stop)
    assert metastore.sources.get(shop.id).status == SourceStatus.READY


def test_connections_that_died_in_the_pool_fail_nothing(metastore, metastore_url):
    with Metastore.connect(metastore_url) as store:
        store.sources.all()
        with store.pool.connection() as conn:
            pid = conn.info.backend_pid
        with metastore.pool.connection() as conn:
            conn.execute("SELECT pg_terminate_backend(%s, 2000)", (pid,))
        assert store.sources.all() == []


def test_a_long_job_is_not_taken_for_one_of_a_stopped_worker(metastore, shop):
    lease = timedelta(minutes=15)

    def long_job(job, context):
        with metastore.pool.connection() as conn:
            conn.execute("UPDATE sync_jobs SET locked_at = now() - interval '1 hour'")
            conn.execute(
                "UPDATE sync_workers SET heartbeat_at = now() - interval '1 hour'"
            )
        deadline = time.monotonic() + 5
        while not metastore.jobs.workers() and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.2)
        assert [worker["id"] for worker in metastore.jobs.workers()] == ["busy"]
        assert metastore.jobs.recover_stale(lease) == []
        return []

    worker = SyncWorker(
        JobContext(metastore, DataSourceProvider(Settings(), metastore)),
        {"long": long_job, CHECK_SOURCE: lambda job, context: []},
        worker_id="busy",
        heartbeat_every=0.05,
    )
    metastore.jobs.enqueue(JobRequest(source_id=shop.id, kind="long"))
    worker.drain()
    worker.close()
    [job] = [job for job in metastore.jobs.recent(shop.id) if job.kind == "long"]
    assert (job.status, job.error) == (JobStatus.DONE, None)


def test_a_closed_source_is_never_handed_out(metastore, shop, monkeypatch):
    provider = DataSourceProvider(Settings(), metastore)
    works = metastore.sources.connection(shop.id)
    provider.get(shop.id)

    def cannot_open(*args):
        raise RuntimeError("no such server")

    metastore.sources.set_connection_url(shop.id, f"{works.url}?application_name=new")
    with monkeypatch.context() as patched:
        patched.setattr("datalyst.sync.datasources.create_datasource", cannot_open)
        with pytest.raises(RuntimeError):
            provider.get(shop.id)
    metastore.sources.set_connection(shop.id, works)
    _, datasource = provider.get(shop.id)
    assert datasource.execute("SELECT 1 AS n").rows == [[1]]
    provider.close()


def test_connections_of_deleted_and_changed_sources_are_closed(
    metastore, database_url, monkeypatch
):
    closed = []
    close = PostgresDataSource.close

    def noted(datasource):
        closed.append(datasource)
        close(datasource)

    monkeypatch.setattr(PostgresDataSource, "close", noted)
    provider = DataSourceProvider(Settings(), metastore)
    kept, changed, deleted = (
        metastore.sources.create(name, "postgresql", database_url)
        for name in ("kept", "changed", "deleted")
    )
    opened = {s.id: provider.get(s.id)[1] for s in (kept, changed, deleted)}
    provider.close_unused()
    assert closed == []
    metastore.sources.delete(deleted.id)
    with metastore.pool.connection() as conn:
        conn.execute(
            "UPDATE data_sources SET include_schemas = %s WHERE id = %s",
            (["public"], changed.id),
        )
    provider.close_unused()
    assert closed == [opened[changed.id], opened[deleted.id]]
    assert provider.get(kept.id)[1] is opened[kept.id]
    provider.close()
