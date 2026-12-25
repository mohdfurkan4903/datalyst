from datalyst.core.exceptions import NotFoundError
from datalyst.core.models import AppConnection, OAuthCode, User
from datalyst.metastore.repositories import UserRepository
from datalyst.services.oauth.refusals import invalid_grant


def require_approved_user(
    users: UserRepository, approval: OAuthCode | AppConnection
) -> User:
    """Who approved the app, unless blocked or given a new password since."""
    try:
        user = users.get(approval.user_id)
    except NotFoundError as e:
        raise invalid_grant() from e
    if not user.active or user.token_version != approval.user_version:
        raise invalid_grant()
    return user
