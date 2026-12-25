from datalyst.api.deps import AppServices
from datalyst.core.exceptions import PermissionDeniedError
from datalyst.security import Principal


def may_upload(app: AppServices, user: Principal) -> bool:
    return user.is_admin or app.config.current().files_user_uploads


def require_uploads(app: AppServices, user: Principal) -> None:
    if not may_upload(app, user):
        raise PermissionDeniedError(
            "Uploading files is turned off. Ask an admin to turn it on."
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
