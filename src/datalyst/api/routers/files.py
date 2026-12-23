import logging
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import Field

from datalyst.api.deps import AppServices, CurrentUser, Services
from datalyst.connectors import UPLOAD_KINDS
from datalyst.connectors.files import FileStore, ImportedTable
from datalyst.connectors.s3 import S3Store
from datalyst.connectors.sheets import SheetsStore
from datalyst.connectors.sqlite import SQLITE_SUFFIXES, UPLOAD_KIND, SQLiteStore
from datalyst.core.exceptions import (
    ConfigurationError,
    DatalystError,
    NotFoundError,
    PermissionDeniedError,
)
from datalyst.core.models import DataSourceInfo, LLMDataPolicy
from datalyst.core.names import chosen_name, personal_name
from datalyst.security import Principal

router = APIRouter(prefix="/api/sources", tags=["files"])
logger = logging.getLogger(__name__)

CHUNK_BYTES = 1024 * 1024
MAX_FILES_PER_ATTACH = 10


class UploadedSource(DataSourceInfo):
    # What to know about how the file was read.
    notes: list[str] = Field(default_factory=list)


def own_store(source_id: int, user: CurrentUser, app: Services) -> FileStore:
    """The folder of a source the caller may manage. This runs before the request
    body is read, so a stranger is refused without uploading anything."""
    source = app.metastore.sources.get(source_id)
    user.require_owner(source.owner_id)
    if source.kind != "files":
        raise ConfigurationError("Only uploaded-file sources hold files.")
    url = app.metastore.sources.connection_url(source_id)
    return FileStore.from_url(files_root(app), url)


OwnStore = Annotated[FileStore, Depends(own_store)]


def own_database(source_id: int, user: CurrentUser, app: Services) -> SQLiteStore:
    source = app.metastore.sources.get(source_id)
    user.require_owner(source.owner_id)
    if source.kind != UPLOAD_KIND:
        raise ConfigurationError("This source is not an uploaded SQLite database.")
    url = app.metastore.sources.connection_url(source_id)
    return SQLiteStore.from_url(files_root(app), url)


OwnDatabase = Annotated[SQLiteStore, Depends(own_database)]


@router.post("/upload", status_code=201)
def upload_source(
    user: CurrentUser,
    app: Services,
    name: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
    llm_data_policy: Annotated[LLMDataPolicy, Form()] = LLMDataPolicy.ROWS,
) -> UploadedSource:
    """Create a data source from an uploaded file. A user's own upload is private
    to them (and admins); an admin's is open to everyone until they change it."""
    limit = check_may_upload(app, user)
    name = chosen_name(name)
    database = Path(file.filename or "").suffix.lower() in SQLITE_SUFFIXES
    store = (SQLiteStore if database else FileStore).create(files_root(app))
    try:
        notes: list[str] = []
        if isinstance(store, SQLiteStore):
            _save_database(app, store, file)
        else:
            notes = [n for t in _import(app, store, file) for n in t.notes]
        source = app.metastore.sources.create(
            name,
            store.scheme,
            store.url,
            llm_data_policy=llm_data_policy,
            owner_id=user.user.id,
            open_to_all=user.is_admin,
            max_owned=limit,
        )
        return UploadedSource(**source.model_dump(), notes=notes)
    except BaseException:
        store.destroy()
        raise


@router.post("/personal/files", status_code=201)
def attach_files(
    user: CurrentUser,
    app: Services,
    files: Annotated[list[UploadFile], File()],
) -> dict:
    """Files attached in a chat. They go to the user's personal source (made the
    first time), which is private to them, so they can ask about them at once."""
    if len(files) > MAX_FILES_PER_ATTACH:
        raise ConfigurationError(
            f"Attach up to {MAX_FILES_PER_ATTACH} files at a time."
        )
    check_may_upload(app, user, personal=True)
    source, store, created = _personal_source(app, user)
    tables: list[ImportedTable] = []
    try:
        sent: set[str] = set()
        for upload in files:
            with received(app, upload) as (path, filename):
                tables += store.add_beside(path, filename, sent)
    except BaseException:
        if created and not store.files():
            app.metastore.sources.delete(source.id)
            store.destroy()
        raise
    files_changed(app, source.id)
    return {
        "source": source,
        "tables": [t.summary() for t in tables],
    }


@router.get("/{source_id}/files")
def list_files(store: OwnStore) -> list[dict]:
    return [
        {
            "table": f.table,
            "size_bytes": f.size_bytes,
            "updated_at": f.updated_at.isoformat(),
        }
        for f in store.files()
    ]


@router.post("/{source_id}/files", status_code=201)
def add_file(
    source_id: int,
    store: OwnStore,
    app: Services,
    file: Annotated[UploadFile, File()],
) -> list[dict]:
    """Add a file to an uploaded-files source; a file with the same name replaces
    the table it made before."""
    imported = _import(app, store, file)
    files_changed(app, source_id)
    return [t.summary() for t in imported]


@router.delete("/{source_id}/files/{table}", status_code=204)
def remove_file(source_id: int, table: str, store: OwnStore, app: Services) -> None:
    store.remove(table)
    files_changed(app, source_id)


@router.get("/{source_id}/database")
def uploaded_database(store: OwnDatabase) -> dict:
    return {
        "size_bytes": store.size_bytes,
        "updated_at": store.updated_at.isoformat(),
    }


@router.put("/{source_id}/database")
def replace_database(
    source_id: int,
    store: OwnDatabase,
    app: Services,
    file: Annotated[UploadFile, File()],
) -> dict:
    """Swap an uploaded SQLite database for a newer copy."""
    tables = _save_database(app, store, file)
    files_changed(app, source_id)
    return {"tables": tables, **uploaded_database(store)}


def delete_files(app: AppServices, source_id: int) -> None:
    """Remove the folder of an uploaded source that is being deleted."""
    kind = app.metastore.sources.get(source_id).kind
    if kind in UPLOAD_KINDS:
        stores = {
            UPLOAD_KIND: SQLiteStore,
            SheetsStore.scheme: SheetsStore,
            S3Store.scheme: S3Store,
        }
        store = stores.get(kind, FileStore)
        url = app.metastore.sources.connection_url(source_id)
        store.from_url(files_root(app), url).destroy()


def _personal_source(
    app: AppServices, user: Principal
) -> tuple[DataSourceInfo, FileStore, bool]:
    """The user's own upload source and its folder, creating both on first use."""
    name = personal_name(user.user.id)
    sources = app.metastore.sources
    try:
        source = sources.get_by_name(name)
    except NotFoundError:
        store = FileStore.create(files_root(app))
        try:
            source = sources.create(
                name,
                "files",
                store.url,
                owner_id=user.user.id,
                open_to_all=False,
            )
        except ConfigurationError:
            # Files attached at the same moment, from another tab, made it first.
            store.destroy()
            source = sources.get_by_name(name)
        except BaseException:
            store.destroy()
            raise
        else:
            return source, store, True
    if source.owner_id != user.user.id or source.kind != "files":
        raise ConfigurationError("Your uploads could not be set up. Ask an admin.")
    url = sources.connection_url(source.id)
    return source, FileStore.from_url(files_root(app), url), False


def require_uploads(app: AppServices, user: Principal) -> None:
    if not user.is_admin and not app.config.current().files_user_uploads:
        raise PermissionDeniedError(
            "Uploading files is turned off. Ask an admin to turn it on."
        )


def check_may_upload(
    app: AppServices, user: Principal, personal: bool = False
) -> int | None:
    """Refuse before anything is read. Returns how many sources they may have."""
    settings = app.config.current()
    require_uploads(app, user)
    if user.is_admin or personal:
        return None
    app.metastore.sources.check_room(user.user.id, settings.files_max_user_sources)
    return settings.files_max_user_sources


def files_changed(app: AppServices, source_id: int) -> None:
    """The files are saved. If listing their tables fails, the worker does it."""
    from datalyst.bootstrap import list_tables_now

    sources = app.metastore.sources
    try:
        list_tables_now(app.config.current(), app.metastore, sources.get(source_id))
    except DatalystError as e:
        logger.warning("Could not list the tables of source %s yet: %s", source_id, e)
    sources.request_check(source_id)


def files_root(app: AppServices) -> Path:
    return Path(app.config.current().files_dir).expanduser()


def _import(
    app: AppServices, store: FileStore, upload: UploadFile
) -> list[ImportedTable]:
    with received(app, upload) as (path, filename):
        return store.add(path, filename)


def _save_database(app: AppServices, store: SQLiteStore, upload: UploadFile) -> int:
    with received(app, upload) as (path, filename):
        return store.save(path, filename)


@contextmanager
def received(app: AppServices, upload: UploadFile) -> Iterator[tuple[Path, str]]:
    """The upload as a temporary file, and the name it was sent with."""
    limit = app.config.current().files_max_upload_mb * 1024 * 1024
    filename = upload.filename or "upload"
    suffix = Path(filename).suffix.lower()
    with tempfile.TemporaryDirectory() as scratch:
        target = Path(scratch) / f"upload{suffix}"
        size = 0
        with target.open("wb") as out:
            while chunk := upload.file.read(CHUNK_BYTES):
                size += len(chunk)
                if size > limit:
                    raise ConfigurationError(
                        f"'{filename}' is larger than the {limit // 1024 // 1024} MB limit."
                    )
                out.write(chunk)
        yield target, filename
