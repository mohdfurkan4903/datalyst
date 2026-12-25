from fastapi import APIRouter

from datalyst.api.routers.files.new_sources import MAX_FILES_PER_ATTACH
from datalyst.api.routers.files.new_sources import router as new_sources_router
from datalyst.api.routers.files.permission import (
    check_may_upload,
    may_upload,
    require_uploads,
)
from datalyst.api.routers.files.receiving import received
from datalyst.api.routers.files.stored_files import router as stored_files_router
from datalyst.api.routers.files.stores import delete_files, files_changed, files_root

__all__ = [
    "MAX_FILES_PER_ATTACH",
    "check_may_upload",
    "delete_files",
    "files_changed",
    "files_root",
    "may_upload",
    "received",
    "require_uploads",
    "router",
]

router = APIRouter()
router.include_router(new_sources_router)
router.include_router(stored_files_router)
