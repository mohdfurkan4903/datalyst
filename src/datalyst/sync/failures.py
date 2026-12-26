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
        "%s failed (attempt %d): %s",
        name_of(job, metastore),
        job.attempts,
        message,
        # An expected problem, such as a database that is down, is told by its message.
        exc_info=None if isinstance(error, DatalystError) else error,
    )
    if job.kind == CHECK_SOURCE:
        _show_on_source(job.source_id, message, metastore)


def name_of(job: Job, metastore: Metastore) -> str:
    """The job, its source and what it is about, as the log calls it."""
    try:
        source = f"'{metastore.sources.get(job.source_id).name}'"
    except NotFoundError:
        source = f"{job.source_id} (deleted)"
    about = f" for {job.target}" if job.target else ""
    return f"Job {job.id} {job.kind}{about} of source {source}"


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
