import re
import secrets
import unicodedata
from collections.abc import Mapping
from typing import Any

from datalyst.core.models import OAuthClient
from datalyst.services.oauth.redirects import is_redirect_allowed
from datalyst.services.oauth.refusals import OAuthError

AUTH_METHODS = ("none", "client_secret_post", "client_secret_basic")
MAX_REDIRECT_URIS = 10
MAX_NAME_LENGTH = 80
UNNAMED = "Unnamed app"
_CLIENT_ID = re.compile(r"dlsc_[A-Za-z0-9_-]{22}")


def is_client_id(text: str) -> bool:
    return _CLIENT_ID.fullmatch(text) is not None


def client_from(metadata: Mapping[str, Any]) -> OAuthClient:
    """A new app, from the metadata it sends about itself."""
    redirect_uris = _checked_redirect_uris(metadata.get("redirect_uris"))
    auth_method = metadata.get("token_endpoint_auth_method") or "client_secret_basic"
    if auth_method not in AUTH_METHODS:
        raise OAuthError(
            "invalid_client_metadata",
            f"token_endpoint_auth_method must be one of {', '.join(AUTH_METHODS)}.",
        )
    _require_if_sent(metadata, "grant_types", "authorization_code")
    _require_if_sent(metadata, "response_types", "code")
    return OAuthClient(
        id="dlsc_" + secrets.token_urlsafe(16),
        name=_visible_name(metadata.get("client_name")),
        redirect_uris=redirect_uris,
        auth_method=auth_method,
    )


def _checked_redirect_uris(uris: Any) -> list[str]:
    if (
        isinstance(uris, list)
        and 1 <= len(uris) <= MAX_REDIRECT_URIS
        and all(isinstance(uri, str) and is_redirect_allowed(uri) for uri in uris)
    ):
        return uris
    raise OAuthError(
        "invalid_redirect_uri",
        "Send 1 to 10 redirect_uris: https, http to localhost, or an app's "
        "own scheme, without a fragment.",
    )


def _require_if_sent(metadata: Mapping[str, Any], field: str, needed: str) -> None:
    sent = metadata.get(field)
    if sent is None or (isinstance(sent, list) and needed in sent):
        return
    raise OAuthError("invalid_client_metadata", f"{field} must include {needed}.")


def _visible_name(name: Any) -> str:
    """An app's name as shown to users, without invisible characters."""
    if not isinstance(name, str):
        return UNNAMED
    visible = "".join(_visible_character(character) for character in name)
    return " ".join(visible.split())[:MAX_NAME_LENGTH] or UNNAMED


def _visible_character(character: str) -> str:
    if character.isspace():
        return " "
    is_control = unicodedata.category(character).startswith("C")
    return character if character.isprintable() and not is_control else ""
