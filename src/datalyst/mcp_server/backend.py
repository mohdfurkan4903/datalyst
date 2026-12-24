from collections.abc import Callable
from typing import Protocol

from datalyst.metastore import Metastore
from datalyst.services import (
    AuthService,
    ConfigService,
    OAuthService,
    QuestionService,
)

TURNED_OFF = (
    "The Datalyst MCP server is turned off. An admin can turn it on under "
    "Settings → Advanced → AI tools."
)


class Backend(Protocol):
    """What the MCP tools use from the application (AppServices fits)."""

    metastore: Metastore
    config: ConfigService
    auth: AuthService
    questions: QuestionService
    oauth: OAuthService


BackendProvider = Callable[[], Backend]
