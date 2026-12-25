from typing import NoReturn

from datalyst.core.exceptions import DatabaseUnreachableError, QueryExecutionError
from datalyst.core.models import Job, JobRequest, SourceStatus, TableRef
from datalyst.sync.job_requests import (
    check_source_request,
    profile_table_request,
    sync_tables_request,
)
from datalyst.sync.setup import JobContext
from datalyst.sync.synchronizer import CheckResult


def check_source(job: Job, context: JobContext) -> list[JobRequest]:
    """Finds the tables that are new, changed or gone."""
    refreshed = context.datasources.refresh(job.source_id)
    try:
        result = context.synchronizer(job.source_id).check()
    except DatabaseUnreachableError as error:
        _raise_with_reason(error, job.source_id, context)
    if refreshed.problems:
        # Questions still work, on what was fetched before.
        context.metastore.sources.set_status(
            job.source_id, SourceStatus.ERROR, " ".join(refreshed.problems)
        )
    fetch_the_rest = [check_source_request(job.source_id)] if refreshed.has_more else []
    read_tables = [
        sync_tables_request(job.source_id, batch, result.fingerprints)
        for batch in result.batches(context.batch_size)
    ]
    profile_tables = _requests_for_old_profiles(job.source_id, result, context)
    return [*fetch_the_rest, *read_tables, *profile_tables]


def _raise_with_reason(
    error: DatabaseUnreachableError, source_id: int, context: JobContext
) -> NoReturn:
    """Asked directly, the database says why. If it answers now, the next check
    works."""
    _, datasource = context.datasources.get(source_id)
    try:
        datasource.check()
    except QueryExecutionError as reason:
        raise DatabaseUnreachableError(str(reason)) from reason
    raise error


def _requests_for_old_profiles(
    source_id: int, result: CheckResult, context: JobContext
) -> list[JobRequest]:
    """Without the tables about to be read: they are profiled after that."""
    about_to_be_read = set(result.diff.to_sync)
    outdated = context.metastore.catalog.tables_to_profile(
        source_id, context.profile_max_age
    )
    return [
        profile_table_request(source_id, ref)
        for ref in outdated
        if ref not in about_to_be_read
    ]


def sync_tables(job: Job, context: JobContext) -> list[JobRequest]:
    """Reads the structure of the tables listed in the job."""
    refs = []
    fingerprints = {}
    for schema_name, name, fingerprint in job.payload.get("tables", []):
        ref = TableRef(schema_name=schema_name, name=name)
        refs.append(ref)
        if fingerprint:
            fingerprints[ref] = fingerprint
    summary = context.synchronizer(job.source_id).sync_tables(
        refs, fingerprints or None
    )
    changed = {*summary.added, *summary.altered}
    return [
        profile_table_request(job.source_id, ref)
        for ref in refs
        if ref.qualified_name in changed
    ]
