import logging
import os
import socket
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta

import psycopg
from opentelemetry.trace import Span

from datalyst import telemetry
from datalyst.core.exceptions import (
    DatabaseUnreachableError,
    DatalystError,
    NotFoundError,
    brief,
)
from datalyst.core.models import Job, JobStatus, SourceStatus
from datalyst.metastore import Metastore
from datalyst.sync.handlers import (
    CHECK_SOURCE,
    HANDLERS,
    Handler,
    JobContext,
    check_source_request,
)

logger = logging.getLogger(__name__)

NO_ANSWER = "The database can't be reached. It is tried again every few minutes."


@dataclass
class WorkerSetup:
    context: JobContext
    poll_interval: float = 2.0
    lease: timedelta = timedelta(minutes=15)
    keep_traces: timedelta = timedelta(days=14)


RETRY_AFTER_SECONDS = 5.0


class SyncWorker:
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
        if isinstance(setup, JobContext):
            setup = WorkerSetup(setup)
        self._context = setup.context
        self._poll_interval = setup.poll_interval
        self._lease = setup.lease
        self._keep_traces = setup.keep_traces
        self._reconfigure = reconfigure
        self._handlers = dict(handlers)
        self.worker_id = (
            worker_id or f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        )
        self._heartbeat_every = heartbeat_every
        self._maintenance_every = maintenance_every
        self._keep_finished = keep_finished
        self._last_heartbeat = 0.0
        self._last_maintenance = 0.0

    @property
    def metastore(self) -> Metastore:
        return self._context.metastore

    def run(self, stop: threading.Event) -> None:
        telemetry.channel.set(telemetry.CHANNEL_WORKER)
        logger.info("Sync worker %s started", self.worker_id)
        try:
            while not stop.is_set():
                try:
                    worked = self.tick()
                except Exception as e:
                    # Usually the metastore restarting. The job it was on, if any,
                    # is taken up again once its lease is over.
                    down = isinstance(e, psycopg.OperationalError)
                    logger.error(
                        "Trying again in %.0f s: %s",
                        RETRY_AFTER_SECONDS,
                        brief(e),
                        exc_info=not down,
                    )
                    stop.wait(RETRY_AFTER_SECONDS)
                    continue
                if not worked:
                    stop.wait(self._poll_interval)
        finally:
            try:
                self.close()
            except psycopg.OperationalError as e:
                logger.warning("Could not sign the worker off: %s", brief(e))
            logger.info("Sync worker %s stopped", self.worker_id)

    def close(self) -> None:
        self.metastore.jobs.remove_worker(self.worker_id)
        self._context.datasources.close()

    def tick(self) -> bool:
        self._apply_new_settings()
        self._housekeeping()
        job = self.metastore.jobs.claim(self.worker_id)
        if job is None:
            return False
        self.process(job)
        return True

    def drain(self, limit: int = 1000) -> int:
        processed = 0
        while processed < limit and self.tick():
            processed += 1
        return processed

    def schedule_due_sources(self) -> int:
        due = self.metastore.sources.due_for_check()
        return self.metastore.jobs.enqueue_many(check_source_request(s) for s in due)

    def process(self, job: Job) -> None:
        token = telemetry.channel.set(telemetry.CHANNEL_WORKER)
        try:
            self._traced(job)
        finally:
            telemetry.channel.reset(token)

    def _traced(self, job: Job) -> None:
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
            self._process(job, span)

    def _process(self, job: Job, span: Span) -> None:
        handler = self._handlers.get(job.kind)
        started = time.perf_counter()
        try:
            if handler is None:
                raise NotFoundError(f"No handler for job kind '{job.kind}'")
            followups = handler(job, self._context)
        except Exception as e:
            logger.warning("Job %s %s raised", job.id, job.kind, exc_info=True)
            span.record_exception(e)
            telemetry.fail(span, f"{type(e).__name__}: {e}")
            self._handle_failure(job, e)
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

    def _apply_new_settings(self) -> None:
        if self._reconfigure is None:
            return
        try:
            setup = self._reconfigure()
        except Exception:
            logger.exception("Could not apply new settings; keeping the current ones")
            return
        if setup is None:
            return
        old = self._context
        self._context = setup.context
        self._poll_interval = setup.poll_interval
        self._lease = setup.lease
        self._keep_traces = setup.keep_traces
        old.datasources.close()
        logger.info("Worker %s picked up new settings", self.worker_id)

    def _handle_failure(self, job: Job, error: Exception) -> None:
        if isinstance(error, DatabaseUnreachableError):
            message = f"{NO_ANSWER} {brief(error.reason)}"
        elif isinstance(error, DatalystError):
            message = brief(error)
        else:
            message = "Unexpected error; the worker log has the details."
        status = self.metastore.jobs.fail(job, message)
        log = logger.error if status == JobStatus.FAILED else logger.warning
        log(
            "Job %s %s failed (attempt %d): %s", job.id, job.kind, job.attempts, message
        )
        if job.kind == CHECK_SOURCE:
            try:
                self.metastore.sources.set_status(
                    job.source_id, SourceStatus.ERROR, message
                )
            except NotFoundError:
                pass

    def _housekeeping(self) -> None:
        now = time.monotonic()
        if now - self._last_heartbeat >= self._heartbeat_every:
            self.metastore.jobs.heartbeat(
                self.worker_id, socket.gethostname(), os.getpid()
            )
            self._last_heartbeat = now
        self.schedule_due_sources()
        if now - self._last_maintenance >= self._maintenance_every:
            if recovered := self.metastore.jobs.recover_stale(self._lease):
                logger.warning("Recovered %d job(s) from stopped workers", recovered)
            self.metastore.jobs.purge(self._keep_finished)
            self.metastore.traces.purge(self._keep_traces)
            self.metastore.tokens.purge_expired()
            self.metastore.oauth.purge()
            self._last_maintenance = now
