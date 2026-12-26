from typing import Literal

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

from datalyst.api.audit import record
from datalyst.api.deps import Admin, Services
from datalyst.api.schemas import ConnectionTest, SettingsUpdate
from datalyst.services.configuration import check_connection

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("")
def list_settings(_: Admin, app: Services) -> list[dict]:
    """Every option with its effective value and where it comes from.

    Secret values are never returned; ``is_set`` tells whether one is stored.
    """
    return app.config.describe()


@router.put("")
def update_settings(body: SettingsUpdate, admin: Admin, app: Services) -> list[dict]:
    could_sign_in = app.config.current().mcp_oauth_enabled
    app.config.update(body.values, body.reset, admin.user.id)
    if could_sign_in and not app.config.current().mcp_oauth_enabled:
        # Not only refused: they must not work again once it is turned on.
        app.metastore.oauth.disconnect_all()
    # Only the names: a value may be a key, or an address with a password.
    changed = [*body.values, *(f"{name} (back to its default)" for name in body.reset)]
    record(app, admin.user, "Changed settings", details=", ".join(changed))
    return app.config.describe()


@router.get("/export", response_class=PlainTextResponse)
def export_settings(
    _: Admin,
    app: Services,
    format: Literal["ini", "env"] = "ini",
    section: str | None = None,
    include_sources: bool = True,
    include_descriptions: bool = True,
) -> PlainTextResponse:
    """The effective configuration as text, in INI style.

    Secrets are always replaced with ``< hidden >``.
    """
    text = app.config.export(
        format,
        section=section,
        include_sources=include_sources,
        include_descriptions=include_descriptions,
        boot=app.boot,
    )
    filename = "datalyst.cfg" if format == "ini" else "datalyst.env"
    return PlainTextResponse(
        text, headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@router.post("/test")
def test_connection(body: ConnectionTest, _: Admin, app: Services) -> dict:
    """Send one small request to the configured model."""
    return check_connection(app.config.current(), body.target)
