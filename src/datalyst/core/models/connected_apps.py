from datetime import datetime

from pydantic import BaseModel


class OAuthClient(BaseModel):
    """An app that registered itself to connect over MCP."""

    id: str
    name: str
    redirect_uris: list[str]
    auth_method: str
    secret_hash: str | None = None


class OAuthCode(BaseModel):
    """What a one-time code stands for: a user's approval of an app."""

    client_id: str
    user_id: int
    user_version: int
    redirect_uri: str
    code_challenge: str
    expired: bool = False


class AppConnection(BaseModel):
    """An app a user approved to act for them over MCP."""

    id: int
    client_id: str
    app_name: str
    redirect_uris: list[str]
    # Where the person was sent when they approved it. None for older connections.
    redirect_uri: str | None = None
    user_id: int
    user_email: str | None = None
    user_version: int
    created_at: datetime
    expires_at: datetime
    last_used_at: datetime | None = None


class AccessToken(BaseModel):
    """A personal access token an AI tool uses to connect over MCP. The secret
    itself is never stored or shown again after it is created."""

    id: int
    user_id: int
    user_email: str | None = None
    name: str
    prefix: str
    created_at: datetime
    expires_at: datetime
    last_used_at: datetime | None = None
