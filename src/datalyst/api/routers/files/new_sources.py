from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile
from pydantic import Field

from datalyst.api.audit import about_source, record
from datalyst.api.deps import AppServices, CurrentUser, Services
from datalyst.api.routers.files.permission import check_may_upload
from datalyst.api.routers.files.personal_source import open_personal_source
from datalyst.api.routers.files.receiving import (
    import_tables,
    received,
    save_database,
)
from datalyst.api.routers.files.stores import files_changed, files_root
from datalyst.connectors.files import FileStore, ImportedTable
from datalyst.connectors.sqlite import SQLITE_SUFFIXES, SQLiteStore
from datalyst.core.exceptions import ConfigurationError
from datalyst.core.models import DataSourceInfo, LLMDataPolicy
from datalyst.core.names import chosen_name

router = APIRouter(prefix="/api/sources", tags=["files"])

MAX_FILES_PER_ATTACH = 10


class UploadedSource(DataSourceInfo):
    # What to know about how the file was read.
    notes: list[str] = Field(default_factory=list)


@router.post("/upload", status_code=201)
def upload_source(
    user: CurrentUser,
    app: Services,
    name: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
    llm_data_policy: Annotated[LLMDataPolicy, Form()] = LLMDataPolicy.ROWS,
    open_to_all: Annotated[bool, Form()] = True,
) -> UploadedSource:
    """Create a data source from an uploaded file. A user's own upload is private
    to them (and admins); an admin's is open to everyone, unless they say otherwise."""
    max_owned = check_may_upload(app, user)
    name = chosen_name(name)
    store = _store_type(file).create(files_root(app))
    try:
        notes = _fill(app, store, file)
        source = app.metastore.sources.create(
            name,
            store.scheme,
            store.url,
            llm_data_policy=llm_data_policy,
            owner_id=user.user.id,
            open_to_all=user.is_admin and open_to_all,
            max_owned=max_owned,
        )
        record(app, user.user, "Added a source", source.name, about_source(source))
        return UploadedSource(**source.model_dump(), notes=notes)
    except BaseException:
        store.destroy()
        raise


def _store_type(upload: UploadFile) -> type[FileStore]:
    suffix = Path(upload.filename or "").suffix.lower()
    return SQLiteStore if suffix in SQLITE_SUFFIXES else FileStore


def _fill(app: AppServices, store: FileStore, upload: UploadFile) -> list[str]:
    """Returns the notes about how the file was read."""
    if isinstance(store, SQLiteStore):
        save_database(app, store, upload)
        return []
    tables = import_tables(app, store, upload)
    return [note for table in tables for note in table.notes]


@router.post("/personal/files", status_code=201)
def attach_files(
    user: CurrentUser,
    app: Services,
    files: Annotated[list[UploadFile], File()],
) -> dict:
    """Files attached in a chat. They go to the user's personal source (made the
    first time), which is private to them, so they can ask about them at once. When
    only some can be read, ``problems`` says what is wrong with the others."""
    if len(files) > MAX_FILES_PER_ATTACH:
        raise ConfigurationError(
            f"Attach up to {MAX_FILES_PER_ATTACH} files at a time."
        )
    check_may_upload(app, user, personal=True)
    personal = open_personal_source(app, user)
    try:
        tables, problems = _import_together(app, personal.store, files)
    except BaseException:
        if personal.is_new and not personal.store.files():
            app.metastore.sources.delete(personal.source.id)
            personal.store.destroy()
        raise
    files_changed(app, personal.source.id)
    return {
        "source": personal.source,
        "tables": [table.summary() for table in tables],
        "problems": problems,
    }


def _import_together(
    app: AppServices, store: FileStore, uploads: list[UploadFile]
) -> tuple[list[ImportedTable], list[str]]:
    """The tables, and why the other files can't be read. Refused if none can."""
    tables: list[ImportedTable] = []
    problems: list[str] = []
    names_taken: set[str] = set()
    for upload in uploads:
        try:
            with received(app, upload) as (path, filename):
                tables += store.add_beside(path, filename, names_taken)
        except ConfigurationError as e:
            name = upload.filename or "A file"
            problems.append(str(e) if name in str(e) else f"{name}: {e}")
    if not tables:
        raise ConfigurationError(" ".join(problems))
    return tables, problems
