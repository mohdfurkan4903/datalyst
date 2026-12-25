import logging
import os
import socket
import threading
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg

from datalyst.core.exceptions import brief
from datalyst.metastore.repositories import JobRepository

logger = logging.getLogger(__name__)


def show_alive(jobs: JobRepository, worker_id: str) -> None:
    jobs.heartbeat(worker_id, socket.gethostname(), os.getpid())


@contextmanager
def shown_alive_during_job(
    jobs: JobRepository, worker_id: str, job_id: int, every_seconds: float
) -> Iterator[None]:
    """A long job would look like one of a stopped worker, and be started again by
    another. So while it runs, a second thread keeps showing that it is worked on."""
    finished = threading.Event()

    def show_until_finished() -> None:
        while not finished.wait(every_seconds):
            try:
                show_alive(jobs, worker_id)
                jobs.renew(job_id, worker_id)
            except psycopg.Error as e:
                logger.warning("Could not show that job %s runs: %s", job_id, brief(e))

    thread = threading.Thread(
        target=show_until_finished, name=f"job-{job_id}-alive", daemon=True
    )
    thread.start()
    try:
        yield
    finally:
        finished.set()
        thread.join()
