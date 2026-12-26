"""Data sources that are kept up to date from Google Sheets."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from datalyst.api.audit import about_source, record
from datalyst.api.deps import AppServices, CurrentUser, Services
from datalyst.api.routers.files import (
    check_may_upload,
    files_changed,
    files_root,
    require_uploads,
)
from datalyst.api.schemas import ExactFields
from datalyst.connectors.sheets import SheetsStore, parse_link, service_account_email
from datalyst.core.connection import (
    PEM_MAX_LENGTH,
    ConnectionSettings,
    GoogleSheet,
    GoogleSheets,
)
from datalyst.core.exceptions import ConfigurationError
from datalyst.core.models import DataSourceInfo, LLMDataPolicy, SourceStatus
from datalyst.core.names import chosen_name

router = APIRouter(prefix="/api/sources", tags=["google sheets"])

MOST_SHEETS = 20
# Every refresh fetches the whole sheet, so less often than a database is looked at.
REFRESH_SECONDS = 900

Links = Annotated[list[str], Field(min_length=1, max_length=MOST_SHEETS)]
Key = Annotated[str | None, Field(max_length=PEM_MAX_LENGTH)]


class SheetsCreate(ExactFields):
    name: str = Field(max_length=200)
    links: Links
    # The JSON key of a service account, for sheets not shared by link.
    service_account_key: Key = None
    llm_data_policy: LLMDataPolicy = LLMDataPolicy.ROWS
    # Only for admins: what a user adds is always private to them.
    open_to_all: bool = True


class SheetsUpdate(BaseModel):
    links: Links
    # Left out: the stored key stays. Empty: it is removed.
    service_account_key: Key = None


def own_sheets(source_id: int, user: CurrentUser, app: Services) -> SheetsStore:
    source = app.metastore.sources.get(source_id)
    user.require_owner(source.owner_id)
    if source.kind != SheetsStore.scheme:
        raise ConfigurationError("This source is not made of Google Sheets.")
    url = app.metastore.sources.connection_url(source_id)
    return SheetsStore.from_url(files_root(app), url)


OwnSheets = Annotated[SheetsStore, Depends(own_sheets)]


@router.post("/google-sheets", status_code=201)
def create_sheets_source(
    body: SheetsCreate, user: CurrentUser, app: Services
) -> DataSourceInfo:
    """A source with the tables of one or more Google Sheets, fetched now and then
    every 15 minutes. Who may add and use one is as for uploaded files."""
    limit = check_may_upload(app, user)
    name = chosen_name(body.name)
    wanted = _sheets(body.links, body.service_account_key or None)
    store = SheetsStore.create(files_root(app))
    try:
        connection = ConnectionSettings(url=store.url, google_sheets=wanted)
        store.refresh(connection, _most_bytes(app), strict=True)
        source = app.metastore.sources.create(
            name,
            store.scheme,
            connection,
            llm_data_policy=body.llm_data_policy,
            sync_interval_seconds=REFRESH_SECONDS,
            owner_id=user.user.id,
            open_to_all=user.is_admin and body.open_to_all,
            max_owned=limit,
        )
        record(app, user.user, "Added a source", source.name, about_source(source))
        return source
    except BaseException:
        store.destroy()
        raise


@router.get("/{source_id}/google-sheets")
def get_sheets(source_id: int, store: OwnSheets, app: Services) -> dict[str, Any]:
    sheets = _stored(app, source_id)
    return {
        "sheets": store.about(sheets.sheets),
        "service_account": service_account_email(sheets.key) if sheets.key else None,
    }


@router.put("/{source_id}/google-sheets", dependencies=[Depends(require_uploads)])
def change_sheets(
    source_id: int,
    body: SheetsUpdate,
    store: OwnSheets,
    user: CurrentUser,
    app: Services,
) -> dict[str, Any]:
    """Other sheets, or another key. Nothing changes unless all can be fetched."""
    key = body.service_account_key
    if key is None:
        key = _stored(app, source_id).key
    connection = ConnectionSettings(
        url=store.url, google_sheets=_sheets(body.links, key or None)
    )
    store.refresh(connection, _most_bytes(app), strict=True)
    app.metastore.sources.set_connection(source_id, connection)
    app.registry.forget(source_id)
    files_changed(app, source_id)
    name = app.metastore.sources.get(source_id).name
    record(app, user.user, "Changed a source", name, "the Google Sheets it reads")
    return get_sheets(source_id, store, app)


@router.post("/{source_id}/google-sheets/refresh")
def refresh_sheets(source_id: int, store: OwnSheets, app: Services) -> dict[str, Any]:
    """Fetches the sheets now instead of at the next turn."""
    connection = app.metastore.sources.connection(source_id)
    problems = store.refresh(connection, _most_bytes(app))
    files_changed(app, source_id)
    if problems:
        app.metastore.sources.set_status(
            source_id, SourceStatus.ERROR, " ".join(problems)
        )
    return get_sheets(source_id, store, app)


def _sheets(links: list[str], key: str | None) -> GoogleSheets:
    found: dict[str, GoogleSheet] = {}
    for link in links:
        if link.strip():
            sheet = parse_link(link)
            found[sheet.id] = sheet
    if not found:
        raise ConfigurationError("Paste the link to a Google Sheet.")
    return GoogleSheets(sheets=list(found.values()), key=key)


def _stored(app: AppServices, source_id: int) -> GoogleSheets:
    sheets = app.metastore.sources.connection(source_id).google_sheets
    if sheets is None:
        raise ConfigurationError("This source has no Google Sheets.")
    return sheets


def _most_bytes(app: AppServices) -> int:
    return app.config.current().files_max_upload_mb * 1024 * 1024
