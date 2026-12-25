"""The folders on this server that hold what sources are made from."""

import logging
from pathlib import Path
from typing import Annotated

from fastapi import Depends

from datalyst.api.deps import AppServices, CurrentUser, Services
from datalyst.connectors import UPLOAD_KINDS
from datalyst.connectors.files import FileStore
from datalyst.connectors.s3 import S3Store
from datalyst.connectors.sheets import SheetsStore
from datalyst.connectors.sqlite import SQLiteStore
from datalyst.core.exceptions import ConfigurationError, DatalystError
from datalyst.security import Principal

logger = logging.getLogger(__name__)

STORES: dict[str, type[FileStore]] = {
    store.scheme: store for store in (FileStore, SQLiteStore, SheetsStore, S3Store)
}


def files_root(app: AppServices) -> Path:
    return Path(app.config.current().files_dir).expanduser()


# These run before the request body is read, so a stranger is refused without
# uploading anything.


def own_store(source_id: int, user: CurrentUser, app: Services) -> FileStore:
    """The folder of a source the caller may manage."""
    url = _own_url(
        app,
        user,
        source_id,
        FileStore.scheme,
        "Only uploaded-file sources hold files.",
    )
    return FileStore.from_url(files_root(app), url)


def own_database(source_id: int, user: CurrentUser, app: Services) -> SQLiteStore:
    url = _own_url(
        app,
        user,
        source_id,
        SQLiteStore.scheme,
        "This source is not an uploaded SQLite database.",
    )
    return SQLiteStore.from_url(files_root(app), url)


OwnStore = Annotated[FileStore, Depends(own_store)]
OwnDatabase = Annotated[SQLiteStore, Depends(own_database)]


def _own_url(
    app: AppServices, user: Principal, source_id: int, kind: str, if_other_kind: str
) -> str:
    source = app.metastore.sources.get(source_id)
    user.require_owner(source.owner_id)
    if source.kind != kind:
        raise ConfigurationError(if_other_kind)
    return app.metastore.sources.connection_url(source_id)


def files_changed(app: AppServices, source_id: int) -> None:
    """The files are saved. If listing their tables fails, the worker does it."""
    from datalyst.bootstrap import list_tables_now

    sources = app.metastore.sources
    try:
        list_tables_now(app.config.current(), app.metastore, sources.get(source_id))
    except DatalystError as e:
        logger.warning("Could not list the tables of source %s yet: %s", source_id, e)
    sources.request_check(source_id)


def delete_files(app: AppServices, source_id: int) -> None:
    """Remove the folder of an uploaded source that is being deleted."""
    kind = app.metastore.sources.get(source_id).kind
    if kind not in UPLOAD_KINDS:
        return
    url = app.metastore.sources.connection_url(source_id)
    STORES[kind].from_url(files_root(app), url).destroy()
