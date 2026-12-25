from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from datalyst.api.deps import Services
from datalyst.api.routers.oauth.answers import (
    NO_STORE,
    refusal,
    server_origin,
    turned_off,
)
from datalyst.api.routers.oauth.form import Form
from datalyst.services.oauth import OAuthError

router = APIRouter(tags=["OAuth"])


@router.post("/oauth/token", include_in_schema=False)
def token(request: Request, app: Services, form: Form) -> Response:
    if not app.oauth.enabled:
        return turned_off()
    try:
        issued = app.oauth.exchange(
            form, request.headers.get("authorization"), server_origin(request, app)
        )
    except OAuthError as e:
        return refusal(e)
    return JSONResponse(issued, headers=NO_STORE)


@router.post("/oauth/revoke", include_in_schema=False)
def revoke(request: Request, app: Services, form: Form) -> Response:
    if not app.oauth.enabled:
        return turned_off()
    try:
        app.oauth.revoke(form, request.headers.get("authorization"))
    except OAuthError as e:
        return refusal(e)
    return Response(status_code=200, headers=NO_STORE)
