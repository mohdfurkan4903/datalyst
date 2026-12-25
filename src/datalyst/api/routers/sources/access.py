from fastapi import APIRouter

from datalyst.api.deps import Admin, Services
from datalyst.api.schemas import SourceAccessUpdate
from datalyst.core.models import SourceAccess

router = APIRouter(prefix="/api/sources", tags=["sources"])


@router.get("/{source_id}/access")
def get_access(source_id: int, _: Admin, app: Services) -> SourceAccess:
    return app.metastore.sources.access(source_id)


@router.put("/{source_id}/access")
def set_access(
    source_id: int, body: SourceAccessUpdate, _: Admin, app: Services
) -> SourceAccess:
    """Let every user use the source, or only the users and groups listed."""
    app.metastore.sources.set_access(
        source_id, body.open_to_all, body.user_ids, body.group_ids
    )
    return app.metastore.sources.access(source_id)
