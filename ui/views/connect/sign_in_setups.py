from typing import NamedTuple

CHATGPT = """\
1. On the web, open [chatgpt.com/plugins](https://chatgpt.com/plugins), press **+** \
and choose **Add custom MCP server**. It needs developer mode, which a workspace admin \
may have to allow.
2. Name it Datalyst and enter the server URL `{url}`.
3. Under Authentication choose **OAuth**, accept the notice and create it.
4. Install it, then sign in to Datalyst and allow it."""

CLAUDE = """\
1. On the web, open \
[claude.ai/customize/connectors](https://claude.ai/customize/connectors) and choose \
**Add → Add custom connector**. On Team and Enterprise plans an owner does this under \
**Organization settings → Connectors**.
2. Enter `{url}`, continue, and choose **OAuth** with **Automatic registration (DCR)**.
3. Connect, then sign in to Datalyst and allow it. It then works in the desktop and \
mobile apps too."""

GEMINI = """\
1. On the web, open [gemini.google.com](https://gemini.google.com), then **Settings → \
Connected Apps → Custom apps → Add a custom app**. Google offers this only in the US, \
in English, for personal accounts.
2. Enter `{url}` and press **Next**.
3. Sign in to Datalyst and allow it."""

CODEX = """\
```bash
codex mcp add datalyst --url {url}
```
```bash
codex mcp login datalyst
```
Your browser opens: sign in to Datalyst and allow it."""

CLAUDE_CODE = """\
```bash
claude mcp add --transport http datalyst {url}
```
Then type `/mcp` in Claude Code, choose datalyst and **Authenticate**. Your browser \
opens: sign in to Datalyst and allow it."""

ANTIGRAVITY = """\
```bash
agy mcp add --type http datalyst {url}
```
Then type `/mcp`, choose datalyst and **Authenticate**, and sign in to Datalyst in the \
browser."""


class SignInSteps(NamedTuple):
    runs_in_cloud: bool  # then it can only reach a public address
    text: str


TOOLS = {
    "ChatGPT": SignInSteps(True, CHATGPT),
    "Claude": SignInSteps(True, CLAUDE),
    "Gemini": SignInSteps(True, GEMINI),
    "Codex": SignInSteps(False, CODEX),
    "Claude Code": SignInSteps(False, CLAUDE_CODE),
    "Antigravity": SignInSteps(False, ANTIGRAVITY),
}


def sign_in_steps(url: str) -> dict[str, SignInSteps]:
    """Setup by signing in, for each tool."""
    return {
        tool: SignInSteps(steps.runs_in_cloud, steps.text.replace("{url}", url))
        for tool, steps in TOOLS.items()
    }
