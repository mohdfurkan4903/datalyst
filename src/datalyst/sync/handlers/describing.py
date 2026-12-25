from collections import defaultdict
from collections.abc import Mapping
from datetime import timedelta
from typing import Any

from datalyst.core.models import (
    DataSchema,
    Job,
    JobRequest,
    LLMDataPolicy,
    QueryResult,
    TableRef,
)
from datalyst.enrichment import describer
from datalyst.sync.job_requests import describe_table_request, embed_source_request
from datalyst.sync.setup import JobContext


def describe_source(job: Job, context: JobContext) -> list[JobRequest]:
    """Finds the tables whose description is missing or outdated."""
    embed_now = [embed_source_request(job.source_id, delay=timedelta(0))]
    if context.llm is None:
        return embed_now
    catalog = context.metastore.catalog
    policy = context.metastore.sources.get(job.source_id).llm_data_policy
    schema = catalog.load_schema(job.source_id, ai_descriptions=False)
    incoming_joins = _incoming_joins_by_table(schema)
    saved_descriptions = catalog.description_state(job.source_id)
    describe_tables = []
    for table in schema.tables:
        key = describer.description_key(
            table, incoming_joins[table.qualified_name], policy, context.llm_model
        )
        if not _is_current(saved_descriptions.get(table.ref), key):
            describe_tables.append(describe_table_request(job.source_id, table.ref))
    return describe_tables or embed_now


def _is_current(saved_description: Mapping[str, Any] | None, key: str) -> bool:
    return (
        saved_description is not None
        and saved_description["description_hash"] == key
        and not saved_description["incomplete"]
    )


def _incoming_joins_by_table(schema: DataSchema) -> defaultdict[str, list[str]]:
    """For each table, the columns of other tables that point to it."""
    incoming_joins = defaultdict(list)
    for table in schema.tables:
        for foreign_key in table.foreign_keys:
            incoming_joins[foreign_key.references_table].append(
                f"{table.qualified_name}.{foreign_key.column}"
            )
    return incoming_joins


def describe_table(job: Job, context: JobContext) -> list[JobRequest]:
    """Lets the AI model describe one table."""
    if context.llm is None:
        return []
    ref = TableRef.parse(job.target)
    catalog = context.metastore.catalog
    schema = catalog.load_schema(job.source_id, tables=[ref], ai_descriptions=False)
    if not schema.tables:
        return []
    table = schema.tables[0]
    policy = context.metastore.sources.get(job.source_id).llm_data_policy
    incoming_joins = catalog.incoming_joins(job.source_id, ref)
    description, usage = describer.describe(
        context.llm,
        table,
        incoming_joins,
        policy,
        _sample_rows(job.source_id, ref, policy, context),
        context.llm_model,
    )
    key = describer.description_key(table, incoming_joins, policy, context.llm_model)
    catalog.save_description(job.source_id, ref, description, key)
    context.metastore.usage.record(job.source_id, usage)
    return [embed_source_request(job.source_id, context.embed_delay)]


def _sample_rows(
    source_id: int, ref: TableRef, policy: LLMDataPolicy, context: JobContext
) -> QueryResult | None:
    """None unless the source's policy lets the model see rows."""
    if policy != LLMDataPolicy.ROWS or not context.describe_sample_rows:
        return None
    introspector = context.datasources.introspector(source_id)
    return introspector.sample_rows(ref, context.describe_sample_rows)
