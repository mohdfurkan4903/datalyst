"""Connect AI tools to Datalyst over MCP: by signing in, or with an access token."""

import json
import os
from datetime import UTC, datetime
from urllib.parse import urlsplit

import pandas as pd
import streamlit as st

from ui.session import (
    API_URL,
    call,
    clear_form,
    client,
    form_key,
    is_admin,
    page_link,
    succeeded,
)

# Where AI tools reach the MCP server, when it differs from what the UI can
# work out (for example behind a proxy with another hostname).
MCP_URL = os.getenv("DATALYST_UI_MCP_URL", "").strip()
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}
TOKEN_PLACEHOLDER = "<your-access-token>"


def mcp_url(path: str, api_url: str = API_URL, page_url: str | None = None) -> str:
    """The address AI tools use. In a deployment the UI and API share one site,
    so the browser's address is right; locally the API has its own port."""
    if MCP_URL:
        return MCP_URL
    api = urlsplit(api_url)
    if api.hostname in LOCAL_HOSTS or not page_url:
        return api_url.rstrip("/") + path
    page = urlsplit(page_url)
    return f"{page.scheme}://{page.netloc}{path}"


def is_public(url: str) -> bool:
    """Whether tools that run in the cloud could reach the address at all."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    return (
        parts.scheme == "https"
        and "." in host
        and host not in LOCAL_HOSTS
        and not host.endswith((".local", ".internal", ".localhost", ".test"))
    )


def sign_in_steps(url: str) -> dict[str, tuple[bool, str]]:
    """Setup by signing in, for each tool: (it runs in the cloud, steps)."""
    return {
        "ChatGPT": (
            True,
            (
                "1. On the web, open [chatgpt.com/plugins](https://chatgpt.com/plugins), "
                "press **+** and choose **Add custom MCP server**. It needs developer "
                "mode, which a workspace admin may have to allow.\n"
                f"2. Name it Datalyst and enter the server URL `{url}`.\n"
                "3. Under Authentication choose **OAuth**, accept the notice and create "
                "it.\n"
                "4. Install it, then sign in to Datalyst and allow it."
            ),
        ),
        "Claude": (
            True,
            (
                "1. On the web, open "
                "[claude.ai/customize/connectors](https://claude.ai/customize/connectors) "
                "and choose **Add → Add custom connector**. On Team and Enterprise plans "
                "an owner does this under **Organization settings → Connectors**.\n"
                f"2. Enter `{url}`, continue, and choose **OAuth** with **Automatic "
                "registration (DCR)**.\n"
                "3. Connect, then sign in to Datalyst and allow it. It then works in the "
                "desktop and mobile apps too."
            ),
        ),
        "Gemini": (
            True,
            (
                "1. On the web, open [gemini.google.com](https://gemini.google.com), then "
                "**Settings → Connected Apps → Custom apps → Add a custom app**. Google "
                "offers this only in the US, in English, for personal accounts.\n"
                f"2. Enter `{url}` and press **Next**.\n"
                "3. Sign in to Datalyst and allow it."
            ),
        ),
        "Codex": (
            False,
            (
                f"```bash\ncodex mcp add datalyst --url {url}\n```\n"
                "```bash\ncodex mcp login datalyst\n```\n"
                "Your browser opens: sign in to Datalyst and allow it."
            ),
        ),
        "Claude Code": (
            False,
            (
                f"```bash\nclaude mcp add --transport http datalyst {url}\n```\n"
                "Then type `/mcp` in Claude Code, choose datalyst and **Authenticate**. "
                "Your browser opens: sign in to Datalyst and allow it."
            ),
        ),
        "Antigravity": (
            False,
            (
                f"```bash\nagy mcp add --type http datalyst {url}\n```\n"
                "Then type `/mcp`, choose datalyst and **Authenticate**, and sign in to "
                "Datalyst in the browser."
            ),
        ),
    }


def snippets(url: str, token: str) -> dict[str, tuple[str, str]]:
    """Setup for common AI tools: (language, text)."""
    header = f"Bearer {token}"
    return {
        "Claude Code": (
            "bash",
            f'claude mcp add --transport http datalyst {url} --header "Authorization: {header}"',
        ),
        "Codex": (
            "toml",
            (
                f'[mcp_servers.datalyst]\nurl = "{url}"\n'
                f'http_headers = {{ Authorization = "{header}" }}'
            ),
        ),
        "Cursor": (
            "json",
            json.dumps(
                {
                    "mcpServers": {
                        "datalyst": {"url": url, "headers": {"Authorization": header}}
                    }
                },
                indent=2,
            ),
        ),
        "VS Code": (
            "json",
            json.dumps(
                {
                    "servers": {
                        "datalyst": {
                            "type": "http",
                            "url": url,
                            "headers": {"Authorization": header},
                        }
                    }
                },
                indent=2,
            ),
        ),
        "Claude Desktop": (
            "json",
            json.dumps(
                {
                    "mcpServers": {
                        "datalyst": {
                            "command": "npx",
                            "args": [
                                "mcp-remote",
                                url,
                                "--header",
                                "Authorization:${DATALYST_AUTH}",
                            ],
                            "env": {"DATALYST_AUTH": header},
                        }
                    }
                },
                indent=2,
            ),
        ),
    }


def render() -> None:
    st.title("Connect AI tools")
    st.caption(
        "Let ChatGPT, Claude, Gemini, Codex, Cursor and other AI tools ask Datalyst questions for "
        "you over MCP. They see only the data sources you can use, and every "
        "question they ask is kept."
    )
    page_link("activity", "See what was asked", icon=":material/history:")
    me = call(client().me) or {}
    settings = me.get("mcp") or {}
    if not settings.get("enabled", True):
        st.info(
            "Connecting AI tools is turned off."
            + (
                " Turn it on under Advanced → AI tools."
                if is_admin()
                else " Ask an admin to turn it on."
            )
        )
        return

    path = settings.get("path", "/mcp")
    url = mcp_url(path, page_url=_page_url())
    if settings.get("public_url") and not MCP_URL:
        url = settings["public_url"] + path
    st.markdown("**MCP server address**")
    st.code(url, language="text")

    if settings.get("oauth"):
        st.subheader("Connect by signing in")
        st.caption(
            "Give the tool the address above. It sends you to Datalyst to sign in "
            "and allow it, so there is no token to copy."
        )
        _sign_in_setup(url)
        _connections()
        st.subheader("Connect with an access token")
        st.caption("For tools that can't open a sign-in page, and for scripts.")

    _new_token(int(settings.get("token_max_days") or 365), url)
    _tokens()
    _setup(url)


def _page_url() -> str | None:
    try:
        return st.context.url
    except AttributeError:
        return None


def _sign_in_setup(url: str) -> None:
    steps = sign_in_steps(url)
    for tab, (in_cloud, text) in zip(st.tabs(list(steps)), steps.values(), strict=True):
        with tab:
            if in_cloud and not is_public(url):
                st.warning(
                    "This tool connects from the internet, so it can't reach the "
                    "address above. Datalyst must be served over https at a public "
                    "address (see the deployment guide)."
                )
            st.markdown(text)


def _connections() -> None:
    everyone = is_admin() and st.toggle("Everyone's apps", key="apps-everyone")
    apps = call(lambda: client().connections(everyone)) or []
    if not apps:
        st.caption("No connected apps yet.")
        return
    rows = []
    for app in apps:
        row = {
            "App": app["name"],
            "Address": app["returns_to"],
            "Connected (UTC)": _time(app["created_at"]).replace(tzinfo=None),
            "Last used (UTC)": _time(app["last_used_at"]).replace(tzinfo=None)
            if app.get("last_used_at")
            else None,
            "Connect again by (UTC)": _time(app["expires_at"]).replace(tzinfo=None),
        }
        if everyone:
            row = {"User": app["user_email"], **row}
        rows.append(row)
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

    names = {
        a["id"]: f"{a['name']} · {a['returns_to']}"
        + (f" · {a['user_email']}" if everyone else "")
        + f" · {_time(a['created_at']):%d %b %H:%M}"
        for a in apps
    }
    with st.popover("Disconnect an app"):
        chosen = st.selectbox(
            "App", list(names), format_func=names.get, key="disconnect-choice"
        )
        st.caption("It stops working at once.")
        if st.button("Disconnect", type="primary", key="disconnect-app") and succeeded(
            lambda: client().disconnect(chosen), "App disconnected"
        ):
            st.rerun()


def _new_token(max_days: int, url: str) -> None:
    created = st.session_state.get("new_token")
    if created:
        st.success(
            f"Token **{created['token']['name']}** created. Copy it now: Datalyst "
            "keeps only a fingerprint and cannot show it again."
        )
        st.code(created["secret"], language="text")
        _setup(url, created["secret"], key="new")
        if st.button("I have copied it", type="primary"):
            del st.session_state["new_token"]
            st.rerun()
        return
    with st.form(form_key("new-token")):
        st.markdown("**New access token**")
        name = st.text_input(
            "Name", placeholder="Claude Code on my laptop", max_chars=100
        )
        days = st.number_input(
            "Expires after (days)",
            min_value=1,
            max_value=max_days,
            value=min(90, max_days),
            step=1,
        )
        if st.form_submit_button("Create token"):
            if not name.strip():
                st.error("Give the token a name, such as the tool it is for.")
                return
            made = call(lambda: client().create_token(name.strip(), int(days)))
            if made:
                clear_form("new-token")
                st.session_state.new_token = made
                st.rerun()


def _tokens() -> None:
    everyone = is_admin() and st.toggle("Everyone's tokens", key="tokens-everyone")
    tokens = call(lambda: client().tokens(everyone)) or []
    if not tokens:
        st.caption("No access tokens yet.")
        return
    now = datetime.now(UTC)
    rows = []
    for token in tokens:
        expires = _time(token["expires_at"])
        row = {
            "Name": token["name"],
            "Token": token["prefix"] + "…",
            "Created (UTC)": _time(token["created_at"]).replace(tzinfo=None),
            "Expires (UTC)": expires.replace(tzinfo=None),
            "Last used (UTC)": _time(token["last_used_at"]).replace(tzinfo=None)
            if token.get("last_used_at")
            else None,
            "Status": "⛔ Expired" if expires <= now else "✅ Active",
        }
        if everyone:
            row = {"User": token["user_email"], **row}
        rows.append(row)
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

    labels = {
        f"{t['name']} ({t['prefix']}…)"
        + (f" · {t['user_email']}" if everyone else ""): t["id"]
        for t in tokens
    }
    with st.popover("Revoke a token"):
        chosen = st.selectbox("Token", list(labels), key="revoke-choice")
        st.caption("Tools using it stop working at once.")
        if st.button("Revoke", type="primary", key="revoke-token") and succeeded(
            lambda: client().delete_token(labels[chosen]), "Token revoked"
        ):
            st.rerun()


def _setup(url: str, token: str = TOKEN_PLACEHOLDER, key: str = "help") -> None:
    with st.expander("How to use the token in your AI tool", expanded=key == "new"):
        tabs = snippets(url, token)
        for tab, (language, text) in zip(
            st.tabs(list(tabs)), tabs.values(), strict=True
        ):
            with tab:
                st.code(text, language=language, wrap_lines=True)
        st.caption(
            "Codex: ~/.codex/config.toml. Cursor: ~/.cursor/mcp.json. VS Code: .vscode/mcp.json. Claude "
            "Desktop: Settings → Developer → Edit config (needs Node.js for "
            "mcp-remote). Tools then offer list_sources, describe_source, ask "
            "and run_sql."
        )


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value)
