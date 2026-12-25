from collections.abc import Mapping
from dataclasses import dataclass

from datalyst.core.addresses import MCP_PATH
from datalyst.core.models import OAuthClient
from datalyst.services.oauth.pkce import is_challenge
from datalyst.services.oauth.redirects import is_same_redirect
from datalyst.services.oauth.refusals import OAuthError


@dataclass(frozen=True)
class AuthorizationRequest:
    """A checked request by an app to act for a user."""

    client: OAuthClient
    redirect_uri: str
    code_challenge: str
    state: str | None


def checked_redirect_uri(client: OAuthClient, uri: str | None) -> str:
    """Where to send the browser back to. An app with one address may leave it out."""
    if not uri and len(client.redirect_uris) == 1:
        uri = client.redirect_uris[0]
    if not uri or not any(
        is_same_redirect(uri, registered) for registered in client.redirect_uris
    ):
        raise OAuthError(
            "invalid_request",
            "The app asked to return to an address it did not register.",
        )
    return uri


def checked_challenge(params: Mapping[str, str]) -> str:
    challenge = params.get("code_challenge", "")
    if params.get("code_challenge_method") != "S256" or not is_challenge(challenge):
        raise OAuthError(
            "invalid_request", "PKCE with code_challenge_method=S256 is required."
        )
    return challenge


def check_resource(resource: str | None, issuer: str) -> None:
    """Refuse to issue a token meant for another server (RFC 8707)."""
    if resource and resource.rstrip("/") not in (issuer, issuer + MCP_PATH):
        raise OAuthError(
            "invalid_target", f"This server's address is {issuer}{MCP_PATH}."
        )
