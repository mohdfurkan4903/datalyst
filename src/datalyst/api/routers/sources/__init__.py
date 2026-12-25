from fastapi import APIRouter

from datalyst.api.routers.sources.access import router as access_router
from datalyst.api.routers.sources.connection import router as connection_router
from datalyst.api.routers.sources.records import router as records_router
from datalyst.api.routers.sources.sync import router as sync_router

router = APIRouter()
router.include_router(records_router)
router.include_router(connection_router)
router.include_router(access_router)
router.include_router(sync_router)
