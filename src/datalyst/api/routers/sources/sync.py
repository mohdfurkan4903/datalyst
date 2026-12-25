from fastapi import APIRouter

from datalyst.api.deps import Admin, Services
from datalyst.sync import check_source_request, describe_source_request

router = APIRouter(prefix="/api/sources", tags=["sources"])


@router.post("/{source_id}/sync", status_code=202)
def sync_source(source_id: int, _: Admin, app: Services) -> dict:
    app.metastore.sources.get(source_id)  # it must exist
    queued = app.metastore.jobs.enqueue(check_source_request(source_id))
    return {"queued": queued is not None}


@router.post("/{source_id}/describe", status_code=202)
def describe_source(
    source_id: int, _: Admin, app: Services, force: bool = False
) -> dict:
    app.metastore.sources.get(source_id)  # it must exist
    if force:
        app.metastore.catalog.clear_description_keys(source_id)
    queued = app.metastore.jobs.enqueue(describe_source_request(source_id))
    return {"queued": queued is not None}


@router.get("/{source_id}/status")
def source_status(source_id: int, _: Admin, app: Services) -> dict:
    return {
        "source": app.metastore.sources.get(source_id),
        "jobs": app.metastore.jobs.counts(source_id),
        "recent_jobs": app.metastore.jobs.recent(source_id, 20),
        "recent_changes": app.metastore.catalog.recent_changes(source_id, 20),
        "workers": app.metastore.jobs.workers(),
    }
