from datalyst.api.deps import AppServices, CurrentUser, Services
from datalyst.core.exceptions import PermissionDeniedError
from datalyst.security import Principal


def may_upload(app: AppServices, user: Principal) -> bool:
    return user.is_admin or app.config.current().files_user_uploads


def require_uploads(app: Services, user: CurrentUser) -> None:
    """As a dependency of a route, it refuses before the request body is read."""
    if not may_upload(app, user):
        raise PermissionDeniedError(
            "Adding files and Google Sheets is turned off. Ask an admin to turn it on."
        )


def check_may_upload(
    app: AppServices, user: Principal, personal: bool = False
) -> int | None:
    """Refuse before anything is read. Returns how many sources they may have, or
    None when that has no limit: for admins, and for files attached in chats
    (``personal``)."""
    most = app.config.current().files_max_user_sources
    require_uploads(app, user)
    if user.is_admin or personal:
        return None
    app.metastore.sources.check_room(user.user.id, most)
    return most
