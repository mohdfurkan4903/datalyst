"""The pages a person sees. Everything an app or a person typed is escaped."""

from collections.abc import Mapping
from html import escape

from fastapi.responses import HTMLResponse

from datalyst.api.routers.oauth.answers import NO_STORE
from datalyst.services.oauth import AuthorizationRequest, describe_redirect

PASSED_ON = (
    "client_id",
    "redirect_uri",
    "response_type",
    "state",
    "code_challenge",
    "code_challenge_method",
    "resource",
)
PAGE_HEADERS = {
    **NO_STORE,
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; "
        "frame-ancestors 'none'"
    ),
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    # Lets the form name its origin, which is checked when it is sent, and nobody
    # else.
    "Referrer-Policy": "same-origin",
}
STYLE = """
:root { color-scheme: light dark; --line: #8884; --muted: #6b7280; }
* { box-sizing: border-box; }
body { font: 16px/1.5 system-ui, sans-serif; margin: 0; padding: 24px 16px;
  min-height: 100vh; display: grid; place-items: center; }
main { width: 100%; max-width: 420px; border: 1px solid var(--line);
  border-radius: 12px; padding: 28px; }
h1 { font-size: 1.35rem; line-height: 1.3; margin: 0 0 12px; overflow-wrap: anywhere; }
p, ul { margin: 0 0 14px; } ul { padding-left: 20px; }
.muted { color: var(--muted); font-size: .9rem; }
.to { border: 1px solid var(--line); border-radius: 8px; padding: 10px 12px;
  overflow-wrap: anywhere; }
.problem { background: #dc26261f; border-radius: 8px; padding: 10px 12px; }
label { display: block; font-size: .9rem; margin-bottom: 12px; }
input { display: block; width: 100%; font: inherit; padding: 9px 11px; margin-top: 4px;
  border: 1px solid var(--line); border-radius: 8px; }
.buttons { display: flex; gap: 10px; margin-top: 18px; }
button { flex: 1; font: inherit; padding: 10px; border-radius: 8px; cursor: pointer;
  border: 1px solid var(--line); background: transparent; color: inherit; }
button.allow { background: #c0283d; border-color: #c0283d; color: #fff; font-weight: 600; }
"""


def message_page(title: str, text: str, status: int) -> HTMLResponse:
    return _page(title, f"<h1>{escape(title)}</h1><p>{escape(text)}</p>", status)


def approval_page(
    asked: AuthorizationRequest,
    params: Mapping[str, str],
    problem: str = "",
    email: str = "",
) -> HTMLResponse:
    """Asks for the password. ``problem`` and ``email`` are from an earlier try."""
    returns_to = describe_redirect(asked.redirect_uri)
    return _page(
        f"Connect {asked.client.name}",
        f"""
<h1>Connect “{escape(asked.client.name)}” to Datalyst?</h1>
<p>It will be able to, as you:</p>
<ul><li>see the data sources you can use, and their tables</li>
<li>ask questions and run read-only queries, and receive the results</li></ul>
<p class="to">You will be sent to <strong>{escape(returns_to)}</strong>.
<span class="muted">Apps choose their own name, so allow this only if you started it
and recognise this address.</span></p>
{_alert(problem)}
<form method="post" action="/oauth/authorize">{_hidden_fields(params)}
{_login_fields(email)}
<div class="buttons">
<button class="allow" name="decision" value="allow">Sign in and allow</button>
<button name="decision" value="deny" formnovalidate>Cancel</button></div></form>
<p class="muted" style="margin:16px 0 0">You can disconnect it at any time in Datalyst,
under Connect AI tools.</p>""",
        401 if problem else 200,
    )


def _alert(problem: str) -> str:
    if not problem:
        return ""
    return f'<p class="problem" role="alert">{escape(problem)}</p>'


def _hidden_fields(params: Mapping[str, str]) -> str:
    """The app's request, sent along with the form."""
    return "".join(
        f'<input type="hidden" name="{field}" value="{escape(params[field])}">'
        for field in PASSED_ON
        if field in params
    )


def _login_fields(email: str) -> str:
    """The cursor starts in the first field that is empty."""
    email_focus = "" if email else " autofocus"
    password_focus = " autofocus" if email else ""
    return (
        f'<label>Email<input type="email" name="email" value="{escape(email)}" '
        f'autocomplete="username" required{email_focus}></label>\n'
        '<label>Password<input type="password" name="password" '
        f'autocomplete="current-password" required{password_focus}></label>'
    )


def _page(title: str, body: str, status: int) -> HTMLResponse:
    return HTMLResponse(
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{escape(title)} · Datalyst</title><style>{STYLE}</style></head>"
        f"<body><main>{body}</main></body></html>",
        status,
        headers=PAGE_HEADERS,
    )
