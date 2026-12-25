from datalyst.bootstrap.durations import limited_duration
from datalyst.metastore import Metastore
from datalyst.security import TokenService
from datalyst.services import AuthService, ConfigService


def build_auth(metastore: Metastore, config: ConfigService) -> AuthService:
    return AuthService(metastore, build_tokens(metastore, config))


def build_tokens(metastore: Metastore, config: ConfigService) -> TokenService:
    return TokenService(
        metastore.signing_key(),
        lambda: limited_duration(minutes=config.current().auth_token_minutes),
    )
