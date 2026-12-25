from typing import Annotated

from fastapi import APIRouter, Depends, File, UploadFile

from datalyst.api.deps import Services
from datalyst.api.routers.files.permission import require_uploads
from datalyst.api.routers.files.receiving import import_tables, save_database
from datalyst.api.routers.files.stores import OwnDatabase, OwnStore, files_changed

router = APIRouter(prefix="/api/sources", tags=["files"])

UPLOADS_ON = [Depends(require_uploads)]


@router.get("/{source_id}/files")
def list_files(store: OwnStore) -> list[dict]:
    return [
        {
            "table": file.table,
            "size_bytes": file.size_bytes,
            "updated_at": file.updated_at.isoformat(),
        }
        for file in store.files()
    ]


@router.post("/{source_id}/files", status_code=201, dependencies=UPLOADS_ON)
def add_file(
    source_id: int,
    store: OwnStore,
    app: Services,
    file: Annotated[UploadFile, File()],
) -> list[dict]:
    """Add a file to an uploaded-files source; a file with the same name replaces
    the tables it made before."""
    tables = import_tables(app, store, file)
    files_changed(app, source_id)
    return [table.summary() for table in tables]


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


@router.put("/{source_id}/database", dependencies=UPLOADS_ON)
def replace_database(
    source_id: int,
    store: OwnDatabase,
    app: Services,
    file: Annotated[UploadFile, File()],
) -> dict:
    """Swap an uploaded SQLite database for a newer copy."""
    table_count = save_database(app, store, file)
    files_changed(app, source_id)
    return {"tables": table_count, **uploaded_database(store)}
