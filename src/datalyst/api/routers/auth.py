from fastapi import APIRouter

from datalyst.api.audit import record
from datalyst.api.caller_address import CallerAddress
from datalyst.api.deps import Credentials, CurrentUser, Services
from datalyst.api.routers.files import may_upload
from datalyst.api.schemas import (
    LoginRequest,
    PasswordChange,
    SetupRequest,
    TokenResponse,
)
from datalyst.core.addresses import MCP_PATH
from datalyst.llm.reading_aloud import can_read_aloud
from datalyst.llm.speech import voice_ready

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login")
def login(body: LoginRequest, app: Services, address: CallerAddress) -> TokenResponse:
    user, token = app.auth.login(body.email, body.password, address)
    record(app, user, "Signed in")
    return _token(app, user, token)


@router.get("/setup")
def setup_status(app: Services) -> dict:
    """Whether this installation still needs its first admin."""
    return {"needs_setup": app.auth.needs_setup()}


@router.post("/setup", status_code=201)
def set_up(body: SetupRequest, app: Services) -> TokenResponse:
    """Create the first admin. Works only while no users exist."""
    user, token = app.auth.set_up(body.email, body.password, body.name)
    record(app, user, "Set up Datalyst as its first admin")
    return _token(app, user, token)


def _token(app, user, token: str) -> TokenResponse:
    return TokenResponse(
        access_token=token,
        expires_in=int(app.auth.tokens.lifetime.total_seconds()),
        user=user,
    )


@router.get("/me")
def me(user: CurrentUser, app: Services) -> dict:
    settings = app.config.current()
    return {
        "user": user.user,
        "admin": user.is_admin,
        "sources": sorted(user.sources) if not user.is_admin else None,
        "limits": {"max_upload_mb": settings.files_max_upload_mb},
        "uploads": may_upload(app, user),
        "voice": voice_ready(settings),
        "natural_voice": can_read_aloud(settings),
        "read_scans": settings.files_read_scans,
        "memory": {
            "enabled": settings.memory_enabled,
            "learn": settings.memory_learn,
        },
        "mcp": {
            "enabled": settings.mcp_enabled,
            "path": MCP_PATH,
            "token_max_days": settings.mcp_token_max_days,
            "oauth": settings.mcp_oauth_enabled,
            "public_url": settings.mcp_public_url,
        },
    }


@router.post("/logout", status_code=204)
def logout(user: CurrentUser, credentials: Credentials, app: Services) -> None:
    """End this sign-in: its token stops working at once."""
    app.auth.sign_out(credentials.credentials)
    record(app, user.user, "Signed out")


@router.post("/password", status_code=204)
def change_password(
    body: PasswordChange, user: CurrentUser, app: Services, address: CallerAddress
) -> None:
    app.auth.change_password(
        user.user, body.current_password, body.new_password, address
    )
    record(app, user.user, "Changed their own password")
