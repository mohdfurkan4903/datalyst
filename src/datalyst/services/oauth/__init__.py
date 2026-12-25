"""OAuth sign-in for AI tools: the authorization server behind the MCP endpoint.

An AI tool registers itself (RFC 7591), sends the user's browser to Datalyst,
and gets a one-time code once the user has signed in and approved it. It
exchanges the code, with the PKCE proof that it started the request, for a
short-lived access token and a refresh token (OAuth 2.1). The tokens open only
the MCP endpoint, acting as that user.
"""

from datalyst.services.oauth.approval_request import AuthorizationRequest
from datalyst.services.oauth.exchange import SCOPE, is_app_token
from datalyst.services.oauth.pkce import pkce_challenge
from datalyst.services.oauth.redirects import describe_redirect, redirect_with
from datalyst.services.oauth.refusals import OAuthError
from datalyst.services.oauth.registration import AUTH_METHODS
from datalyst.services.oauth.service import OAuthService

__all__ = [
    "AUTH_METHODS",
    "SCOPE",
    "AuthorizationRequest",
    "OAuthError",
    "OAuthService",
    "describe_redirect",
    "is_app_token",
    "pkce_challenge",
    "redirect_with",
]
