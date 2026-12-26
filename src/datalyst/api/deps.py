from dataclasses import dataclass, field
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from datalyst.config import BootSettings
from datalyst.core.exceptions import AuthenticationError
from datalyst.metastore import Metastore
from datalyst.security import Principal
from datalyst.services import (
    AnalystRegistry,
    AuthService,
    ConfigService,
    DescribingService,
    OAuthService,
    QuestionService,
)


@dataclass
class AppServices:
    metastore: Metastore
    config: ConfigService
    auth: AuthService
    registry: AnalystRegistry
    questions: QuestionService
    boot: BootSettings | None = None
    oauth: OAuthService = field(init=False)
    describing: DescribingService = field(init=False)

    def __post_init__(self) -> None:
        self.oauth = OAuthService(self.metastore, self.auth, self.config)
        self.describing = DescribingService(self.metastore, self.registry, self.config)


_bearer = HTTPBearer(auto_error=False)


def services(request: Request) -> AppServices:
    return request.app.state.services


Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]


def principal(request: Request, credentials: Credentials) -> Principal:
    if credentials is None:
        raise AuthenticationError("Sign in first.")
    user = services(request).auth.authenticate(credentials.credentials)
    request.state.user_id = user.user.id  # for the line this request gets in the log
    return user


def admin(user: Annotated[Principal, Depends(principal)]) -> Principal:
    user.require_admin()
    return user


Services = Annotated[AppServices, Depends(services)]
CurrentUser = Annotated[Principal, Depends(principal)]
Admin = Annotated[Principal, Depends(admin)]
