from fastapi import APIRouter

from datalyst.api.audit import emails, named, record
from datalyst.api.deps import Admin, AppServices, Services
from datalyst.api.schemas import SourceAccessUpdate
from datalyst.core.models import SourceAccess

router = APIRouter(prefix="/api/sources", tags=["sources"])


@router.get("/{source_id}/access")
def get_access(source_id: int, _: Admin, app: Services) -> SourceAccess:
    return app.metastore.sources.access(source_id)


@router.put("/{source_id}/access")
def set_access(
    source_id: int, body: SourceAccessUpdate, admin: Admin, app: Services
) -> SourceAccess:
    """Let every user use the source, or only the users and groups listed."""
    app.metastore.sources.set_access(
        source_id,
        body.open_to_all,
        body.user_ids,
        body.group_ids,
        known_user_ids=body.known_user_ids,
        known_group_ids=body.known_group_ids,
    )
    access = app.metastore.sources.access(source_id)
    name = app.metastore.sources.get(source_id).name
    who = _who_can_use(app, access)
    record(app, admin.user, "Changed who can use a source", name, who)
    return access


def _who_can_use(app: AppServices, access: SourceAccess) -> str:
    if access.open_to_all:
        return "everyone"
    groups = {group.id: group.name for group in app.metastore.groups.all()}
    chosen = {
        "people": named(access.user_ids, emails(app)),
        "groups": named(access.group_ids, groups),
    }
    shown = "; ".join(f"{kind}: {names}" for kind, names in chosen.items() if names)
    return shown or "only admins"
