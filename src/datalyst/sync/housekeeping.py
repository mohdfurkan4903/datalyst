import logging
import time
from datetime import timedelta

from datalyst.metastore import Metastore
from datalyst.sync.failures import name_of
from datalyst.sync.job_requests import check_source_request
from datalyst.sync.setup import WorkerSetup
from datalyst.sync.signs_of_life import show_alive

# In the log these lines come from the worker.
logger = logging.getLogger("datalyst.sync.worker")


class Housekeeping:
    """What a worker does between jobs: it shows that it is alive, plans the checks
    of sources, takes over jobs from stopped workers, deletes what is old and closes
    connections nobody needs."""

    def __init__(
        self,
        worker_id: str,
        *,
        heartbeat_every: float,
        maintenance_every: float,
        keep_finished: timedelta,
    ) -> None:
        self._worker_id = worker_id
        self._heartbeat_every = heartbeat_every
        self._maintenance_every = maintenance_every
        self._keep_finished = keep_finished
        self._last_heartbeat = 0.0
        self._last_maintenance = 0.0

    def do_what_is_due(self, setup: WorkerSetup) -> None:
        metastore = setup.context.metastore
        now = time.monotonic()
        if now - self._last_heartbeat >= self._heartbeat_every:
            show_alive(metastore.jobs, self._worker_id)
            self._last_heartbeat = now
        _plan_due_checks(metastore)
        if now - self._last_maintenance >= self._maintenance_every:
            _take_over_abandoned_jobs(metastore, setup.lease)
            self._delete_what_is_old(metastore, setup.keep_traces)
            setup.context.datasources.close_unused()
            self._last_maintenance = now

    def _delete_what_is_old(self, metastore: Metastore, keep_traces: timedelta) -> None:
        metastore.jobs.purge(self._keep_finished)
        metastore.traces.purge(keep_traces)
        metastore.tokens.purge_expired()
        metastore.oauth.purge()


def _plan_due_checks(metastore: Metastore) -> None:
    due = metastore.sources.due_for_check()
    metastore.jobs.enqueue_many(check_source_request(source_id) for source_id in due)


def _take_over_abandoned_jobs(metastore: Metastore, lease: timedelta) -> None:
    for job in metastore.jobs.recover_stale(lease):
        name = name_of(job, metastore)
        logger.warning("%s was left by a stopped worker: taken over", name)
