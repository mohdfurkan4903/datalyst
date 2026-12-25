import streamlit as st

from ui.views.connect.token_setups import snippets

TOKEN_PLACEHOLDER = "<your-access-token>"


def show_token_setups(
    url: str, token: str = TOKEN_PLACEHOLDER, is_open: bool = False
) -> None:
    with st.expander("How to use the token in your AI tool", expanded=is_open):
        setups = snippets(url, token)
        tabs = st.tabs(list(setups))
        for tab, (language, text) in zip(tabs, setups.values(), strict=True):
            with tab:
                st.code(text, language=language, wrap_lines=True)
        st.caption(
            "Codex: ~/.codex/config.toml. Cursor: ~/.cursor/mcp.json. VS Code: "
            ".vscode/mcp.json. Claude Desktop: Settings → Developer → Edit config "
            "(needs Node.js for mcp-remote). Tools then offer list_sources, "
            "describe_source, ask and run_sql."
        )
