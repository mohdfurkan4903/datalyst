from collections.abc import Mapping

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse, Response

from datalyst.api.audit import record
from datalyst.api.caller_address import caller_address
from datalyst.api.deps import AppServices, Services
from datalyst.api.routers.oauth.answers import NO_STORE, server_origin
from datalyst.api.routers.oauth.form import Form
from datalyst.api.routers.oauth.pages import approval_page, message_page
from datalyst.core.exceptions import AuthenticationError, TooBusyError
from datalyst.services.oauth import AuthorizationRequest, OAuthError, redirect_with

router = APIRouter(tags=["OAuth"])


class _Refused(Exception):
    """Shown to the person as a page. Never a redirect to the app: anyone can
    register one, so a link here would forward people from this trusted address to
    any site (RFC 9700)."""

    def __init__(self, title: str, text: str, status: int) -> None:
        super().__init__(text)
        self.page = message_page(title, text, status)


@router.get("/oauth/authorize", include_in_schema=False)
def authorize(request: Request, app: Services) -> Response:
    params = dict(request.query_params)
    try:
        asked = _checked_request(request, app, params)
    except _Refused as refused:
        return refused.page
    return approval_page(asked, params)


@router.post("/oauth/authorize", include_in_schema=False)
def decide(request: Request, app: Services, form: Form) -> Response:
    try:
        _refuse_other_sites(request, app)
        asked = _checked_request(request, app, form)
    except _Refused as refused:
        return refused.page
    if form.get("decision") != "allow":
        return _back_to_app(
            request,
            app,
            asked,
            error="access_denied",
            error_description="The user did not approve the app.",
        )
    email = form.get("email", "").strip()
    try:
        code = app.oauth.approve(
            asked, email, form.get("password", ""), caller_address(request)
        )
    except (AuthenticationError, TooBusyError) as e:
        return approval_page(asked, form, problem=str(e), email=email)
    user = app.metastore.users.get_by_email(email)
    record(app, user, "Connected an app", asked.client.name)
    return _back_to_app(request, app, asked, code=code)


def _refuse_other_sites(request: Request, app: AppServices) -> None:
    if _is_from_our_page(request, app):
        return
    raise _Refused(
        "This request came from another site",
        "Go back to the app and connect it again. If this keeps happening, an "
        "admin should set the site's address in Datalyst under Settings → "
        "Advanced → AI tools.",
        403,
    )


def _is_from_our_page(request: Request, app: AppServices) -> bool:
    """Whether the approval form was sent from our own page, not by a script on
    another site. Browsers say so themselves; scripts can't change it."""
    site = request.headers.get("sec-fetch-site")
    if site is not None:
        return site == "same-origin"
    origin = request.headers.get("origin")
    return origin is None or origin == server_origin(request, app)


def _checked_request(
    request: Request, app: AppServices, params: Mapping[str, str]
) -> AuthorizationRequest:
    if not app.oauth.enabled:
        raise _Refused(
            "Connecting apps is turned off",
            "An admin can turn it on in Datalyst under Settings → Advanced → AI tools.",
            404,
        )
    try:
        app.oauth.redirect_target(params)
        return app.oauth.check_request(params, server_origin(request, app))
    except OAuthError as e:
        raise _Refused("This app can't connect", e.description, 400) from e


def _back_to_app(
    request: Request, app: AppServices, asked: AuthorizationRequest, **answer: str
) -> Response:
    issuer = server_origin(request, app)
    # 303: the browser must not send the form, with the password, along.
    return RedirectResponse(
        redirect_with(asked.redirect_uri, **answer, state=asked.state, iss=issuer),
        303,
        headers={**NO_STORE, "Referrer-Policy": "no-referrer"},
    )
