import hashlib
from datetime import timedelta
from typing import Any

from datalyst.core.models import JobRequest, TableRef

CHECK_SOURCE = "check_source"
SYNC_TABLES = "sync_tables"
PROFILE_TABLE = "profile_table"
INFER_RELATIONSHIPS = "infer_relationships"
DESCRIBE_SOURCE = "describe_source"
DESCRIBE_TABLE = "describe_table"
EMBED_SOURCE = "embed_source"

# The lowest number runs first.
PRIORITY = {
    CHECK_SOURCE: 10,
    SYNC_TABLES: 20,
    PROFILE_TABLE: 50,
    INFER_RELATIONSHIPS: 60,
    DESCRIBE_SOURCE: 70,
    DESCRIBE_TABLE: 75,
    EMBED_SOURCE: 80,
}


def check_source_request(source_id: int) -> JobRequest:
    return _request(CHECK_SOURCE, source_id)


def sync_tables_request(
    source_id: int, refs: list[TableRef], fingerprints: dict[TableRef, str]
) -> JobRequest:
    tables = [[ref.schema_name, ref.name, fingerprints.get(ref)] for ref in refs]
    return _request(
        SYNC_TABLES, source_id, target=_name_of_set(refs), payload={"tables": tables}
    )


def profile_table_request(source_id: int, ref: TableRef) -> JobRequest:
    return _request(PROFILE_TABLE, source_id, target=ref.qualified_name)


def infer_relationships_request(source_id: int, delay: timedelta) -> JobRequest:
    return _request(INFER_RELATIONSHIPS, source_id, delay=delay)


def describe_source_request(source_id: int) -> JobRequest:
    return _request(DESCRIBE_SOURCE, source_id)


def describe_table_request(source_id: int, ref: TableRef) -> JobRequest:
    return _request(DESCRIBE_TABLE, source_id, target=ref.qualified_name)


def embed_source_request(source_id: int, delay: timedelta) -> JobRequest:
    return _request(EMBED_SOURCE, source_id, delay=delay)


def _request(kind: str, source_id: int, **more: Any) -> JobRequest:
    return JobRequest(source_id=source_id, kind=kind, priority=PRIORITY[kind], **more)


def _name_of_set(refs: list[TableRef]) -> str:
    """The same for the same tables in any order: of waiting jobs with one target,
    the queue keeps only the first."""
    names = sorted(ref.qualified_name for ref in refs)
    digest = hashlib.sha1("\n".join(names).encode()).hexdigest()[:16]
    return f"{len(names)}:{digest}"
