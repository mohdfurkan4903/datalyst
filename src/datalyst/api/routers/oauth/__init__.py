"""OAuth endpoints that let AI tools connect by signing the user in.

``/oauth/authorize`` is a page people see: it always asks for the password, so
no other site can approve an app on a signed-in user's behalf, and it needs no
cookies. The rest is called by the apps themselves.
"""

from fastapi import APIRouter

from datalyst.api.routers.oauth.approval import router as approval_router
from datalyst.api.routers.oauth.connected_apps import router as connected_apps_router
from datalyst.api.routers.oauth.discovery import router as discovery_router
from datalyst.api.routers.oauth.registration import router as registration_router
from datalyst.api.routers.oauth.tokens import router as tokens_router

router = APIRouter()
router.include_router(discovery_router)
router.include_router(registration_router)
router.include_router(tokens_router)
router.include_router(approval_router)
router.include_router(connected_apps_router)
