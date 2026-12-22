# Connecting AI tools

Datalyst is an [MCP](https://modelcontextprotocol.io) server, so AI tools can ask it questions. A tool acts as the person who connected it: it sees only the data that person can use, and its questions are kept like any other.

The server address is your site's address plus `/mcp`, for example `https://datalyst.example.com/mcp`.

## Connect

**By signing in.** Give the tool the server address. It opens a Datalyst page where you sign in and allow it. The **Connect AI tools** page shows the steps for each tool.

| Tool | Needs |
|---|---|
| ChatGPT, Claude (web, desktop, mobile), Gemini | A public `https` address |
| Codex, Claude Code, Antigravity | Any address your computer can open |

**With an access token**, for scripts and tools that can't sign in. Create a token on the **Connect AI tools** page and paste it into the setup shown there. For Claude Code:

```bash
claude mcp add --transport http datalyst https://datalyst.example.com/mcp --header "Authorization: Bearer <your-access-token>"
```

**As a local command.** Tools that can only start a program can run `datalyst mcp`, with the token in `DATALYST_ACCESS_TOKEN` and the same `DATALYST_METASTORE_URL` and `DATALYST_SECRET_KEY` as the server.

## What a tool can do

| Tool | Does |
|---|---|
| `list_sources` | Lists the data sources you can use |
| `describe_source` | Shows tables, columns, keys and joins |
| `ask` | Answers a question in plain English |
| `run_sql` | Runs one read-only query |

## Security

- Access is checked on every request. Revoking a token, blocking a user or changing their access works at once.
- Tokens and sign-in codes are stored only as hashes. A token works only for MCP, and expires after a year at most.
- Connecting an app always asks for the password, and shows the address the user is sent to.
- Changing a password disconnects the apps connected by signing in. Access tokens stay: revoke them separately.
- Answers go to the AI tool's provider. Text in your data can also try to mislead an AI that reads it. Datalyst itself stays read-only whatever it is told, but the tool may be connected to other things.

Admins can turn this off, allow only access tokens, or limit the rows sent (200 by default) under **Advanced → AI tools**.

## With your own proxy

The included Caddy setup needs nothing more. With another proxy, send these paths to the API (port 8000) and everything else to the web app:

- `/api/*`, `/health`, `/ready`
- `/mcp`
- `/oauth/*`
- `/.well-known/oauth-authorization-server`, `/.well-known/oauth-protected-resource` and `/.well-known/oauth-protected-resource/mcp`

Pass the original `Host` header and set `X-Forwarded-Proto`. If you can't, set the site's address in `mcp.public_url` under **Advanced → AI tools**. To keep the web app private, publish only the last three groups.
