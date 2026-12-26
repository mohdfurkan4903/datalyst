"""How the whole app looks, as far as Streamlit's theme can't say it."""

import streamlit as st

from ui.design import LOGO

# Streamlit centers button labels and has no list of links with a menu at the
# bottom, so these few rules are ours. Grays are see-through, to fit both themes. The
# names of buttons in "icons-" rows are only hidden from view: screen readers need them.
# Streamlit's own CSV is hidden, as Excel would run formulas in it: see csv_file.
# The name of an opened menu keeps its color: Streamlit's is too dark in dark mode.
STYLE = """<style>
.st-key-chats button, .st-key-new-chat button, .st-key-account button {
  justify-content: flex-start; padding-left: .5rem; padding-right: .5rem;
}
.st-key-chats button > div, .st-key-new-chat button > div,
.st-key-account button > div, .st-key-account button > div > div:first-child {
  justify-content: flex-start; min-width: 0; width: 100%;
}
.st-key-chats { gap: 0; }
.st-key-chats button p {
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.st-key-chats button:hover, .st-key-open-chat button {
  background: rgba(128, 128, 128, .16);
}
[data-testid="stSidebarUserContent"] { padding-bottom: 0; }
[data-testid="stSidebarUserContent"] > div > [data-testid="stVerticalBlock"] {
  min-height: calc(100dvh - 5rem);
}
[data-testid="stLayoutWrapper"]:has(> .st-key-account) {
  position: sticky; bottom: 0; margin-top: auto; z-index: 1;
  background: SIDEBAR;
}
.st-key-account { padding: .5rem 0 1rem; }
[class*="st-key-icons-"] button [data-testid="stMarkdownContainer"] {
  position: absolute; width: 1px; height: 1px; overflow: hidden;
  clip-path: inset(50%);
}
[class*="st-key-icons-"] button > div > div[aria-hidden="true"] { display: none; }
[class*="st-key-icons-"] button { opacity: .7; }
[class*="st-key-icons-"] button:hover, [class*="st-key-icons-"] button:focus-visible {
  opacity: 1;
}
[data-testid="stElementToolbarButton"]:has([aria-label="Download as CSV"]) {
  display: none;
}
.st-key-page-title { margin-bottom: -.25rem; }
[class*="st-key-row-"] {
  border-bottom: 1px solid rgba(128, 136, 148, .25); padding: .75rem 0;
}
[class*="st-key-row-"] [data-testid="stCaptionContainer"] { margin-top: .125rem; }
[data-testid="stChatMessage"] { background: transparent; padding: .25rem 0; }
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {
  background: rgba(128, 136, 148, .14); border-radius: 14px;
  margin-left: auto; max-width: 80%; padding: .625rem 1rem; width: fit-content;
}
[data-testid="stChatMessageAvatarUser"] { display: none; }
[data-testid="stSidebarHeader"] { position: relative; }
[data-testid="stSidebarHeader"]::after {
  content: "Datalyst"; font-size: 1.0625rem; font-weight: 650; pointer-events: none;
  position: absolute; left: 2.625rem; top: 50%; transform: translateY(-50%);
}
.stApp a[href^="mailto:"] {
  color: inherit !important; pointer-events: none; text-decoration: none !important;
}
[data-testid="stPopoverButton"][kind="tertiary"][aria-expanded="true"] {
  color: inherit;
}
[data-testid="stMain"] { scrollbar-gutter: stable; }
</style>"""

# On a phone the menu covers the page. A page link closes it, also the link to the
# page that is already open. Streamlit has the button only while the menu is open.
CLOSE_AFTER_LINK = """<script>
if (!window.datalystMenu) {
  window.datalystMenu = true;
  document.addEventListener("click", (event) => {
    if (window.innerWidth < 768 &&
        event.target.closest?.('[data-testid="stPageLink-NavLink"]'))
      document.querySelector('[data-testid="stSidebarCollapseButton"] button')?.click();
  });
}
</script>"""


def style() -> None:
    theme = "dark" if st.context.theme.type == "dark" else "light"
    sidebar_color = st.get_option(f"theme.{theme}.sidebar.backgroundColor")
    st.html(STYLE.replace("SIDEBAR", sidebar_color or "inherit"))
    st.html(CLOSE_AFTER_LINK, unsafe_allow_javascript=True)
    st.logo(LOGO, size="large")
