import os
from urllib.parse import urlsplit

import streamlit as st

from ui.session import API_URL

# Where AI tools reach the MCP server, when it differs from what the UI can
# work out (for example behind a proxy with another hostname).
MCP_URL = os.getenv("DATALYST_UI_MCP_URL", "").strip()
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}
PRIVATE_ENDINGS = (".local", ".internal", ".localhost", ".test")


def address_for_tools(settings: dict) -> str:
    """The address to show, by what an admin set and where the app is open."""
    path = settings.get("path", "/mcp")
    if settings.get("public_url") and not MCP_URL:
        return settings["public_url"] + path
    return mcp_url(path, page_url=_page_url())


def mcp_url(path: str, api_url: str = API_URL, page_url: str | None = None) -> str:
    """The address AI tools use. In a deployment the UI and API share one site,
    so the browser's address is right; locally the API has its own port."""
    if MCP_URL:
        return MCP_URL
    is_local = urlsplit(api_url).hostname in LOCAL_HOSTS
    if is_local or not page_url:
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
        and not host.endswith(PRIVATE_ENDINGS)
    )


def _page_url() -> str | None:
    try:
        return st.context.url
    except AttributeError:
        return None
