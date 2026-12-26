import streamlit as st

from ui.design import page_title, section
from ui.session import client, is_admin, needed, page_link
from ui.views.connect.address import address_for_tools, is_public
from ui.views.connect.connected_apps import show_connected_apps
from ui.views.connect.new_token import show_new_token
from ui.views.connect.setup_help import show_token_setups
from ui.views.connect.sign_in_setups import sign_in_steps
from ui.views.connect.tokens import show_tokens

LONGEST_TOKEN_DAYS = 365  # unless an admin set another limit


def render() -> None:
    page_title(
        "Connect AI tools",
        "Let ChatGPT, Claude, Gemini, Codex, Cursor and other AI tools ask Datalyst "
        "questions for you over MCP. They see only the data sources you can use, and "
        "every question they ask is kept.",
    )
    page_link("activity", "See what was asked", icon=":material/history:")
    settings = needed(client().account.me).get("mcp") or {}
    if not settings.get("enabled", True):
        _say_it_is_turned_off()
        return
    url = address_for_tools(settings)
    section("Address", "What a tool asks for as its MCP server address.")
    st.code(url, language="text")
    if settings.get("oauth"):
        section(
            "Connect by signing in",
            "Give the tool the address above. It sends you to Datalyst to sign in "
            "and allow it, so there is no token to copy.",
        )
        _show_sign_in_steps(url)
        show_connected_apps()
        section(
            "Connect with an access token",
            "For tools that can't open a sign-in page, and for scripts.",
        )
    else:
        section("Connect with an access token", "The tool sends it with each question.")
    show_new_token(int(settings.get("token_max_days") or LONGEST_TOKEN_DAYS), url)
    show_tokens()
    if not st.session_state.get("new_token"):  # shown with the token itself then
        show_token_setups(url)


def _say_it_is_turned_off() -> None:
    if is_admin():
        what_to_do = "Turn it on under Advanced → AI tools."
    else:
        what_to_do = "Ask an admin to turn it on."
    st.info(f"Connecting AI tools is turned off. {what_to_do}")


def _show_sign_in_steps(url: str) -> None:
    steps_by_tool = sign_in_steps(url)
    tabs = st.tabs(list(steps_by_tool))
    for tab, steps in zip(tabs, steps_by_tool.values(), strict=True):
        with tab:
            if steps.runs_in_cloud and not is_public(url):
                st.warning(
                    "This tool connects from the internet, so it can't reach the "
                    "address above. Datalyst must be served over https at a public "
                    "address (see the deployment guide)."
                )
            st.markdown(steps.text)
