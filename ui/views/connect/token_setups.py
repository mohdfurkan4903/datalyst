"""How to give an AI tool the address and a token: a command, or a piece of its
configuration file."""

import json


def snippets(url: str, token: str) -> dict[str, tuple[str, str]]:
    """Setup for common AI tools: (language, text)."""
    authorization = f"Bearer {token}"
    headers = {"Authorization": authorization}
    return {
        "Claude Code": ("bash", _claude_code_command(url, authorization)),
        "Codex": ("toml", _codex_config(url, authorization)),
        "Cursor": (
            "json",
            _as_json({"mcpServers": {"datalyst": {"url": url, "headers": headers}}}),
        ),
        "VS Code": (
            "json",
            _as_json(
                {
                    "servers": {
                        "datalyst": {"type": "http", "url": url, "headers": headers}
                    }
                }
            ),
        ),
        "Claude Desktop": (
            "json",
            _as_json({"mcpServers": {"datalyst": _local_proxy(url, authorization)}}),
        ),
    }


def _claude_code_command(url: str, authorization: str) -> str:
    return (
        f"claude mcp add --transport http datalyst {url} "
        f'--header "Authorization: {authorization}"'
    )


def _codex_config(url: str, authorization: str) -> str:
    return (
        f'[mcp_servers.datalyst]\nurl = "{url}"\n'
        f'http_headers = {{ Authorization = "{authorization}" }}'
    )


def _local_proxy(url: str, authorization: str) -> dict:
    """Claude Desktop starts a program, which passes everything on to the address."""
    return {
        "command": "npx",
        "args": ["mcp-remote", url, "--header", "Authorization:${DATALYST_AUTH}"],
        "env": {"DATALYST_AUTH": authorization},
    }


def _as_json(config: dict) -> str:
    return json.dumps(config, indent=2)
