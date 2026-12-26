from typing import Any

from datalyst.core.models import DataSourceInfo


def describe_source_state(source: DataSourceInfo) -> dict[str, Any]:
    described: dict[str, Any] = {
        "id": source.id,
        "name": source.name,
        "kind": source.kind,
        "status": source.status.value,
    }
    if source.description:
        described["description"] = source.description
    if source.status_detail:
        described["problem"] = source.status_detail
    synced_at = source.last_synced_at
    described["last_synced_at"] = synced_at.isoformat() if synced_at else None
    return described
