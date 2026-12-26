# Connecting AI tools

Datalyst is an [MCP](https://modelcontextprotocol.io) server, so AI tools can ask it questions. A tool acts as the person who connected it: it sees only the data that person can use, and its questions are kept like any other.

The AI tool can write its own queries, which Datalyst checks and runs. That works even before you set up an AI model in Datalyst. Only the `ask` tool needs one.

The server address is your site's address plus `/mcp`, for example `https://datalyst.example.com/mcp`.

## Connect

There are three ways. The **Connect AI tools** page in Datalyst shows the same steps with your own address filled in.

### By signing in

The simplest way. The tool opens a Datalyst page where you sign in and allow it. ChatGPT, Claude and Gemini connect from the internet, so they need a public `https` address. The others need any address your computer can open.

| Tool | Steps |
|---|---|
| ChatGPT | On [chatgpt.com/plugins](https://chatgpt.com/plugins), press **+**, then **Add custom MCP server**. This needs developer mode. Enter the address and choose **OAuth** |
| Claude (web, desktop, mobile) | On [claude.ai/customize/connectors](https://claude.ai/customize/connectors), choose **Add → Add custom connector**. Enter the address, then **OAuth** with **Automatic registration (DCR)**. On Team and Enterprise plans, an owner does this |
| Gemini | On [gemini.google.com](https://gemini.google.com), open **Settings → Connected Apps → Custom apps → Add a custom app** and enter the address. Google offers this only in the US, in English, for personal accounts |
| Claude Code | Run the command below, then type `/mcp`, choose datalyst and **Authenticate** |
| Codex | Run the two commands below |
| Antigravity | Run the command below, then type `/mcp`, choose datalyst and **Authenticate** |

Claude Code:

```bash
claude mcp add --transport http datalyst https://datalyst.example.com/mcp
```

Codex:

```bash
codex mcp add datalyst --url https://datalyst.example.com/mcp
```

```bash
codex mcp login datalyst
```

Antigravity:

```bash
agy mcp add --type http datalyst https://datalyst.example.com/mcp
```

### With an access token

For scripts, and tools that can't sign in. Create a token on the **Connect AI tools** page and put it in place of `YOUR-TOKEN`.

Claude Code:

```bash
claude mcp add --transport http datalyst https://datalyst.example.com/mcp --header "Authorization: Bearer YOUR-TOKEN"
```

Codex, in `~/.codex/config.toml`:

```toml
[mcp_servers.datalyst]
url = "https://datalyst.example.com/mcp"
http_headers = { Authorization = "Bearer YOUR-TOKEN" }
```

Cursor, in `~/.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "datalyst": {
      "url": "https://datalyst.example.com/mcp",
      "headers": {"Authorization": "Bearer YOUR-TOKEN"}
    }
  }
}
```

VS Code, in `.vscode/mcp.json`:

```json
{
  "servers": {
    "datalyst": {
      "type": "http",
      "url": "https://datalyst.example.com/mcp",
      "headers": {"Authorization": "Bearer YOUR-TOKEN"}
    }
  }
}
```

Claude Desktop, under **Settings → Developer → Edit config**. It needs Node.js:

```json
{
  "mcpServers": {
    "datalyst": {
      "command": "npx",
      "args": ["mcp-remote", "https://datalyst.example.com/mcp", "--header", "Authorization:${DATALYST_AUTH}"],
      "env": {"DATALYST_AUTH": "Bearer YOUR-TOKEN"}
    }
  }
}
```

### As a local command

For a tool that can only start a program, on a machine where Datalyst is [installed without Docker](install-without-docker.md). It runs `datalyst mcp` with these variables:

```json
{
  "mcpServers": {
    "datalyst": {
      "command": "/opt/datalyst/.venv/bin/datalyst",
      "args": ["mcp"],
      "env": {
        "DATALYST_ACCESS_TOKEN": "YOUR-TOKEN",
        "DATALYST_METASTORE_URL": "postgresql://datalyst:PASSWORD@localhost:5432/datalyst",
        "DATALYST_SECRET_KEY": "YOUR-SECRET-KEY",
        "DATALYST__FILES__DIR": "/opt/datalyst/data/files"
      }
    }
  }
}
```

The last three are the same as the server's. `DATALYST__FILES__DIR` is the folder with uploaded files and copies of Google Sheets and buckets, as a full path, because the tool starts the command in a folder of its own. If the server has a `DATALYST_SQLITE_DIR`, add that too.

The address and the key open everything Datalyst stores, so only use this on a machine and with a tool you trust that much.

## What a tool can do

| Tool | Does | Takes |
|---|---|---|
| `list_sources` | Lists the data sources you can use, and what each is about | – |
| `describe_source` | Shows tables, columns, keys and joins | `source`, `search`, `offset`, `limit` (30 tables) |
| `ask` | Answers a question asked in plain English, with the rows and, if [that is on](using.md#answers-in-plain-english), a text that says what they show | `question`, `source`, `conversation_id` to follow up, `max_rows` |
| `run_sql` | Runs one read-only query | `sql`, `source`, `max_rows` |

`source` is a name or number from `list_sources`. It can be left out when there is only one.

`ask` never needs it: Datalyst works out which source holds the answer, and the answer names it. If it isn't sure, it runs nothing and replies with the status `choose_source`, a recommended source and the alternatives, so that the tool can ask you which one you mean.

## Check that it works

Ask the tool: "Which data sources does Datalyst have?" It should call `list_sources`. If it can't connect:

| Problem | What to do |
|---|---|
| 401 or "unauthorized" | The token is wrong, expired or revoked, or the person is blocked. Make a new one or sign in again |
| 404 | The address must end in `/mcp`, and your proxy must send [these paths](https.md#any-other-proxy) to the API. Or an admin turned AI tools off under **Advanced → AI tools** |
| The sign-in page shows the wrong address | Set `DATALYST__MCP__PUBLIC_URL` to the site's address |
| No data sources | The person has no access to any. An admin sets this under **Data** |

## Security

- Access is checked on every request. Revoking a token, blocking a user or changing their access works at once.
- Tokens and sign-in codes are stored only as hashes. A token works only for MCP, and expires after a year at most (unless an admin allows longer).
- Connecting an app always asks for the password, and shows the address the user is sent to.
- Changing a password disconnects the apps connected by signing in. Access tokens stay: revoke them separately.
- Answers go to the AI tool's provider. Text in your data can also try to mislead an AI that reads it. Datalyst itself stays read-only whatever it is told, but the tool may be connected to other things.

Admins can turn this off, allow only access tokens, or limit the rows sent (200 by default) under **Advanced → AI tools**.

## With your own proxy

The included Caddy setup needs nothing more. For Nginx or another proxy, [this page](https.md#any-other-proxy) lists the paths and headers AI tools need.

To let AI tools in from the internet but keep the web app private, publish only `/mcp`, `/oauth/*` and the `/.well-known/...` paths.
