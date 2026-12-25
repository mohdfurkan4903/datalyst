from fastapi import APIRouter

from datalyst.api.deps import Admin, AppServices, Services
from datalyst.api.schemas import SourceAccess

router = APIRouter(prefix="/api/sources", tags=["sources"])


@router.get("/{source_id}/access")
def get_access(source_id: int, _: Admin, app: Services) -> SourceAccess:
    return _stored_access(app, source_id)


@router.put("/{source_id}/access")
def set_access(
    source_id: int, body: SourceAccess, _: Admin, app: Services
) -> SourceAccess:
    """Let every user use the source, or only the users listed."""
    app.metastore.sources.set_access(source_id, body.open_to_all, body.user_ids)
    return _stored_access(app, source_id)


def _stored_access(app: AppServices, source_id: int) -> SourceAccess:
    open_to_all, user_ids = app.metastore.sources.access(source_id)
    return SourceAccess(open_to_all=open_to_all, user_ids=user_ids)
