import logging
import os
import socket
import threading
import time
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import timedelta

import psycopg
from opentelemetry.trace import Span

from datalyst import telemetry
from datalyst.core.exceptions import NotFoundError, brief
from datalyst.core.models import Job, JobRequest
from datalyst.metastore import Metastore
from datalyst.sync.failures import record_failure
from datalyst.sync.handlers import HANDLERS, Handler
from datalyst.sync.housekeeping import Housekeeping
from datalyst.sync.setup import JobContext, WorkerSetup
from datalyst.sync.signs_of_life import shown_alive_during_job

RETRY_AFTER_SECONDS = 5.0

logger = logging.getLogger(__name__)


class SyncWorker:
    """Takes jobs from the queue in the metastore, one at a time. Several workers
    can share the queue."""

    def __init__(
        self,
        setup: WorkerSetup | JobContext,
        handlers: Mapping[str, Handler] = HANDLERS,
        *,
        worker_id: str | None = None,
        reconfigure: Callable[[], WorkerSetup | None] | None = None,
        heartbeat_every: float = 10.0,
        maintenance_every: float = 60.0,
        keep_finished: timedelta = timedelta(days=7),
    ) -> None:
        """``reconfigure`` returns another setup when the settings have changed."""
        self._setup = WorkerSetup(setup) if isinstance(setup, JobContext) else setup
        self._reconfigure = reconfigure
        self._handlers = dict(handlers)
        self.worker_id = worker_id or _unique_worker_id()
        self._heartbeat_every = heartbeat_every
        self._housekeeping = Housekeeping(
            self.worker_id,
            heartbeat_every=heartbeat_every,
            maintenance_every=maintenance_every,
            keep_finished=keep_finished,
        )

    @property
    def metastore(self) -> Metastore:
        return self._setup.context.metastore

    def run(self, stop: threading.Event) -> None:
        telemetry.channel.set(telemetry.CHANNEL_WORKER)
        logger.info("Sync worker %s started", self.worker_id)
        try:
            while not stop.is_set():
                self._work_or_wait(stop)
        finally:
            try:
                self.close()
            except psycopg.OperationalError as e:
                logger.warning("Could not sign the worker off: %s", brief(e))
            logger.info("Sync worker %s stopped", self.worker_id)

    def _work_or_wait(self, stop: threading.Event) -> None:
        try:
            had_a_job = self.tick()
        except Exception as e:
            # Usually the metastore restarting. The job it was on, if any,
            # is taken up again once its lease is over.
            is_outage = isinstance(e, psycopg.OperationalError)
            logger.error(
                "Trying again in %.0f s: %s",
                RETRY_AFTER_SECONDS,
                brief(e),
                exc_info=not is_outage,
            )
            stop.wait(RETRY_AFTER_SECONDS)
            return
        if not had_a_job:
            stop.wait(self._setup.poll_interval)

    def close(self) -> None:
        self.metastore.jobs.remove_worker(self.worker_id)
        self._setup.context.datasources.close()

    def drain(self, limit: int = 1000) -> int:
        """Does the waiting jobs, and returns how many there were."""
        processed = 0
        while processed < limit and self.tick():
            processed += 1
        return processed

    def tick(self) -> bool:
        """Does the next job. False if none is waiting."""
        self._apply_new_settings()
        self._housekeeping.do_what_is_due(self._setup)
        job = self.metastore.jobs.claim(self.worker_id)
        if job is None:
            return False
        self.process(job)
        return True

    def _apply_new_settings(self) -> None:
        if self._reconfigure is None:
            return
        try:
            new_setup = self._reconfigure()
        except Exception:
            logger.exception("Could not apply new settings; keeping the current ones")
            return
        if new_setup is None:
            return
        old_setup, self._setup = self._setup, new_setup
        old_setup.context.datasources.close()
        logger.info("Worker %s picked up new settings", self.worker_id)

    def process(self, job: Job) -> None:
        with self._traced(job) as span:
            started = time.perf_counter()
            try:
                followups = self._handle(job)
            except Exception as e:
                logger.warning("Job %s %s raised", job.id, job.kind, exc_info=True)
                span.record_exception(e)
                telemetry.fail(span, f"{type(e).__name__}: {e}")
                record_failure(job, e, self.metastore)
                return
            telemetry.set_attributes(span, **{"datalyst.job.followups": len(followups)})
            self.metastore.jobs.enqueue_many(followups)
            self.metastore.jobs.complete(job.id)
            logger.info(
                "Job %s %s:%s done in %.0f ms, %d follow-up(s)",
                job.id,
                job.kind,
                job.target or job.source_id,
                (time.perf_counter() - started) * 1000,
                len(followups),
            )

    def _handle(self, job: Job) -> list[JobRequest]:
        handler = self._handlers.get(job.kind)
        if handler is None:
            raise NotFoundError(f"No handler for job kind '{job.kind}'")
        with shown_alive_during_job(
            self.metastore.jobs, self.worker_id, job.id, self._seconds_between_signs()
        ):
            return handler(job, self._setup.context)

    def _seconds_between_signs(self) -> float:
        """Often enough for a short lease too."""
        return min(self._heartbeat_every, self._setup.lease.total_seconds() / 3)

    @contextmanager
    def _traced(self, job: Job) -> Iterator[Span]:
        previous_channel = telemetry.channel.set(telemetry.CHANNEL_WORKER)
        try:
            with telemetry.operation(
                telemetry.OPERATION_JOB,
                f"job {job.kind}",
                source_id=job.source_id,
                summary=job.target or None,
                **{
                    "datalyst.job.id": job.id,
                    "datalyst.job.kind": job.kind,
                    "datalyst.job.attempt": job.attempts,
                    "datalyst.worker": self.worker_id,
                },
            ) as span:
                yield span
        finally:
            telemetry.channel.reset(previous_channel)


def _unique_worker_id() -> str:
    return f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
