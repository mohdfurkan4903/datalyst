"""Connect AI tools to Datalyst over MCP: access tokens and ready-made configs."""

import json
import os
from datetime import UTC, datetime
from urllib.parse import urlsplit

import pandas as pd
import streamlit as st

from ui.session import API_URL, call, client, is_admin, succeeded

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


def snippets(url: str, token: str) -> dict[str, tuple[str, str]]:
    """Setup for common AI tools: (language, text)."""
    header = f"Bearer {token}"
    return {
        "Claude Code": (
            "bash",
            f'claude mcp add --transport http datalyst {url} --header "Authorization: {header}"',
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
        "Let Claude, Cursor, VS Code and other AI tools ask Datalyst questions for "
        "you over MCP. They see only the data sources you can use, and every "
        "question they ask is in your History and Traces."
    )
    me = call(client().me) or {}
    settings = me.get("mcp") or {}
    if not settings.get("enabled", True):
        st.info(
            "Connecting AI tools is turned off."
            + (
                " Turn it on under Settings → AI tools."
                if is_admin()
                else " Ask an admin to turn it on."
            )
        )
        return

    url = mcp_url(settings.get("path", "/mcp"), page_url=_page_url())
    st.markdown("**MCP server address**")
    st.code(url, language="text")

    _new_token(int(settings.get("token_max_days") or 365), url)
    _tokens()
    _setup(url)


def _page_url() -> str | None:
    try:
        return st.context.url
    except AttributeError:
        return None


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
    with st.form("new-token", clear_on_submit=True):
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
    with st.expander("How to add Datalyst to your AI tool", expanded=key == "new"):
        tabs = snippets(url, token)
        for tab, (language, text) in zip(
            st.tabs(list(tabs)), tabs.values(), strict=True
        ):
            with tab:
                st.code(text, language=language, wrap_lines=True)
        st.caption(
            "Cursor: ~/.cursor/mcp.json. VS Code: .vscode/mcp.json. Claude "
            "Desktop: Settings → Developer → Edit config (needs Node.js for "
            "mcp-remote). Tools then offer list_sources, describe_source, ask "
            "and run_sql."
        )


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value)
