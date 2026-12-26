from typing import Annotated

from fastapi import APIRouter, Query

from datalyst.api.deps import Admin, Services
from datalyst.core.models import AuditEntry

router = APIRouter(prefix="/api/audit", tags=["audit"])


@router.get("")
def list_changes(
    _: Admin,
    app: Services,
    search: Annotated[str | None, Query(max_length=200)] = None,
    before: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
) -> list[AuditEntry]:
    """Who signed in and who changed what, newest first. For the next page, pass
    the last ``id`` as ``before``."""
    return app.metastore.audit.page(search=search or None, before=before, limit=limit)
