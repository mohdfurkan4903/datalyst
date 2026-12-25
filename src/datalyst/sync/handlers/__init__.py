"""What each kind of job does. A handler returns the jobs that follow from it."""

from collections.abc import Callable

from datalyst.core.models import Job, JobRequest
from datalyst.sync.handlers.describing import describe_source, describe_table
from datalyst.sync.handlers.embedding import embed_source
from datalyst.sync.handlers.profiling import infer_relationships, profile_table
from datalyst.sync.handlers.reading_tables import check_source, sync_tables
from datalyst.sync.job_requests import (
    CHECK_SOURCE,
    DESCRIBE_SOURCE,
    DESCRIBE_TABLE,
    EMBED_SOURCE,
    INFER_RELATIONSHIPS,
    PROFILE_TABLE,
    SYNC_TABLES,
)
from datalyst.sync.setup import JobContext

Handler = Callable[[Job, JobContext], list[JobRequest]]

HANDLERS: dict[str, Handler] = {
    CHECK_SOURCE: check_source,
    SYNC_TABLES: sync_tables,
    PROFILE_TABLE: profile_table,
    INFER_RELATIONSHIPS: infer_relationships,
    DESCRIBE_SOURCE: describe_source,
    DESCRIBE_TABLE: describe_table,
    EMBED_SOURCE: embed_source,
}
