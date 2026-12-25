from datalyst.core.models import Job, JobRequest, RelationshipOrigin, TableRef
from datalyst.enrichment import pipeline
from datalyst.sync.job_requests import (
    describe_source_request,
    infer_relationships_request,
)
from datalyst.sync.setup import JobContext


def profile_table(job: Job, context: JobContext) -> list[JobRequest]:
    """Looks at the values in one table."""
    ref = TableRef.parse(job.target)
    catalog = context.metastore.catalog
    schema = catalog.load_schema(job.source_id, tables=[ref])
    if not schema.tables:
        return []
    result = pipeline.profile(
        context.datasources.introspector(job.source_id),
        schema.tables[0],
        context.profile_sample_rows,
    )
    catalog.save_profiles(
        job.source_id, ref, result.profiles, result.values, result.sample_values
    )
    return [infer_relationships_request(job.source_id, context.infer_delay)]


def infer_relationships(job: Job, context: JobContext) -> list[JobRequest]:
    """Finds joins that the database doesn't declare."""
    catalog = context.metastore.catalog
    schema = catalog.load_schema(
        job.source_id,
        min_confidence=0,
        origins=[RelationshipOrigin.DECLARED, RelationshipOrigin.HUMAN],
    )
    inferred = pipeline.relationships(
        context.datasources.introspector(job.source_id), schema
    )
    catalog.replace_inferred_relationships(job.source_id, inferred)
    return [describe_source_request(job.source_id)]
