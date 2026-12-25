import base64
import hmac
from collections.abc import Mapping
from urllib.parse import unquote_plus

from datalyst.core.models import OAuthClient
from datalyst.metastore.repositories import OAuthRepository
from datalyst.metastore.repositories.tokens import token_hash
from datalyst.services.oauth.refusals import OAuthError
from datalyst.services.oauth.registration import is_client_id


def find_client(store: OAuthRepository, client_id: str) -> OAuthClient | None:
    # Postgres can't look up text with NUL characters, only fail.
    return store.client(client_id) if is_client_id(client_id) else None


def authenticated_client(
    store: OAuthRepository, params: Mapping[str, str], authorization: str | None
) -> OAuthClient:
    """The app that sent a request, which must prove it if it has a secret."""
    client_id, secret = _credentials(params, authorization)
    client = find_client(store, client_id)
    if client is None:
        raise OAuthError("invalid_client", "Unknown client.", 401)
    if client.secret_hash is not None and not hmac.compare_digest(
        token_hash(secret), client.secret_hash
    ):
        raise OAuthError("invalid_client", "Wrong client secret.", 401)
    return client


def _credentials(
    params: Mapping[str, str], authorization: str | None
) -> tuple[str, str]:
    """The client id and the secret. Either way of sending them is accepted: apps
    mix them up."""
    if authorization and authorization.lower().startswith("basic "):
        return _basic_credentials(authorization)
    return params.get("client_id", ""), params.get("client_secret", "")


def _basic_credentials(authorization: str) -> tuple[str, str]:
    encoded = authorization[len("basic ") :].strip()
    try:
        decoded = base64.b64decode(encoded, validate=True).decode()
    except ValueError:
        return "", ""
    client_id, _, secret = decoded.partition(":")
    return unquote_plus(client_id), unquote_plus(secret)
