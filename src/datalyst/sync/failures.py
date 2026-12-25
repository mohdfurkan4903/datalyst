import logging

from datalyst.core.exceptions import (
    DatabaseUnreachableError,
    DatalystError,
    NotFoundError,
    brief,
)
from datalyst.core.models import Job, JobStatus, SourceStatus
from datalyst.metastore import Metastore
from datalyst.sync.job_requests import CHECK_SOURCE

NO_ANSWER = "The database can't be reached. It is tried again every few minutes."

# In the log these lines come from the worker.
logger = logging.getLogger("datalyst.sync.worker")


def record_failure(job: Job, error: Exception, metastore: Metastore) -> None:
    """Has the job tried again, unless that was its last attempt, and lets people
    see what is wrong."""
    message = _message_for_people(error)
    status = metastore.jobs.fail(job, message)
    logger.log(
        logging.ERROR if status == JobStatus.FAILED else logging.WARNING,
        "Job %s %s failed (attempt %d): %s",
        job.id,
        job.kind,
        job.attempts,
        message,
    )
    if job.kind == CHECK_SOURCE:
        _show_on_source(job.source_id, message, metastore)


def _message_for_people(error: Exception) -> str:
    if isinstance(error, DatabaseUnreachableError):
        return f"{NO_ANSWER} {brief(error.reason)}"
    if isinstance(error, DatalystError):
        return brief(error)
    return "Unexpected error; the worker log has the details."


def _show_on_source(source_id: int, message: str, metastore: Metastore) -> None:
    try:
        metastore.sources.set_status(source_id, SourceStatus.ERROR, message)
    except NotFoundError:
        pass  # deleted in the meantime
