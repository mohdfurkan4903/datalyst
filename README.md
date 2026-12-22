# Datalyst

An open-source AI data analyst your team runs on its own servers. People ask questions in plain English in a web app; Datalyst finds the right tables, writes the SQL, checks that it is read-only, runs it and shows the answer as a table and chart.

Bring your own model: OpenAI, Anthropic, Google Gemini, Groq, Ollama, LM Studio, vLLM or any OpenAI-compatible server.

## Features

- **Web app for the whole team**: ask questions, see charts, keep history, rate answers.
- **Set up in the browser**: the first visit creates the admin; the AI model, API keys, databases and users are all configured in the UI.
- **Remembers**: follow-up questions build on the chat, chats can be reopened days later, and each user's definitions and preferences are remembered across chats (see [Memory](#memory)).
- **Understands messy databases**: profiles columns, infers joins that were never declared, and writes descriptions with the LLM, so cryptic legacy schemas work without manual documentation.
- **Stays in sync**: a background worker notices schema changes within minutes and re-reads only what changed.
- **Traces every answer**: each question, query and background job is recorded as an OpenTelemetry trace (every step, AI call and database query, with timings, tokens and the log lines written meanwhile) and shown in the web app (see [Tracing and logs](#tracing-and-logs)).
- **Works from your AI tools**: ChatGPT, Claude, Gemini, Codex, Cursor, VS Code and other MCP clients ask Datalyst questions with the same access rules and tracing as the web app (see [Connect AI tools (MCP)](#connect-ai-tools-mcp)).
- **Read-only by design**, enforced in three independent layers (see [Safety](#safety)).
- **Connects the way production databases require**: verified TLS (CA and host name checks, client certificates), SSH tunnels through a bastion with pinned host keys, and passwordless cloud sign-in with AWS IAM, Microsoft Entra ID or Google Cloud IAM. Stored credentials are encrypted (see [docs/deployment.md](docs/deployment.md#encryption-ssh-tunnels-and-cloud-sign-in)).
- **Simple access control**: admins manage everything; each database is open to all users or only to the users an admin picks.
- **Scales out**: stateless API and worker processes share one Postgres metastore.

Supported data sources, each tested in CI on every version listed:

| Source | Versions |
|---|---|
| PostgreSQL | 13, 14, 15, 16, 17, 18, including managed services built on them (Amazon RDS and Aurora, Cloud SQL, Azure, Supabase, Neon) |
| MySQL | 8.0, 8.4, 9 |
| MariaDB | 10.11, 11.4, 11.8 (connect with a `mysql://` address) |
| SQL Server | 2017, 2019, 2022, 2025. Azure SQL Database and Managed Instance use the same connector but are not part of CI |
| Oracle Database | 18c, 21c, 26ai. 12.1, 12.2 and 19c use the same connector but are not part of CI, as Oracle publishes no open image of them |
| ClickHouse | 24.3, 24.8, 25.3, 25.8, 26.3, 26.8 (the long-term support versions), over HTTP. ClickHouse Cloud uses the same connector but is not part of CI |
| MongoDB | 6.0, 7.0, 8.0, 8.2, 9.0. Atlas uses the same connector but is not part of CI |
| SQLite | Version 3 files: a live file on the server, or an uploaded copy |
| Uploaded files | CSV, Excel (`.xlsx`, `.xlsm`) and Parquet |

Older versions (PostgreSQL 12 and earlier, MySQL 5.7) are past their end of life and not supported. More sources are on the [roadmap](#roadmap).

## Install

Requirements: Docker with Compose v2.

```bash
git clone https://github.com/mohdfurkan4903/datalyst.git && cd datalyst
```

```bash
cp deploy/.env.example deploy/.env
```

Set `METASTORE_PASSWORD` in `deploy/.env` to any long random value.

Start everything (web UI, API, background worker, a Postgres metastore and an HTTPS proxy):

```bash
docker compose -f deploy/compose.yaml up -d --build
```

Open `http://localhost` and:

1. **Create the admin account.** The setup page appears only while no users exist.
2. **Choose the AI model** under **Settings → AI model**: provider, model and API key, then **Save and test**.
3. **Add a database** under **Settings → Data**, using a read-only login. The worker reads its structure, profiles it and links its tables within a minute or two.
4. **Invite your team** under **Settings → People**. Every database is open to all users unless you limit it to picked users under **Data → Manage**.

See [docs/deployment.md](docs/deployment.md) for HTTPS on your domain, connecting databases safely, a managed Postgres, scaling, upgrades, backups, monitoring and a security checklist.

## Configuration

Almost everything is configured at runtime and kept in the metastore; environment variables are only needed to start.

**Needed to start** (environment variables or a `.env` file):

| Variable | Description |
|---|---|
| `DATALYST_METASTORE_URL` | Postgres where Datalyst keeps everything it knows. Set for you by `deploy/compose.yaml`. |
| `DATALYST_SECRET_KEY` | Recommended. Encrypts database passwords, certificates and SSH keys in the metastore. Any long random value, for example from `openssl rand -base64 32`. |

The key that signs sign-ins is created in the metastore on first start.

**Everything else** is on the **Settings** page (admins only): **Model** and **Embeddings** up front, and the tuning sections (Descriptions, Answers, Retrieval, Queries, Worker, Sign-in, Tracing, AI tools) under **Advanced**. Changes reach every API and worker process within a few seconds, with no restart. API keys are never shown again after saving.

Database connections (passwords, certificates, SSH keys) are encrypted in the metastore when `DATALYST_SECRET_KEY` is set. LLM API keys are not yet, so protect the metastore and its backups like any database that holds credentials (see [docs/deployment.md](docs/deployment.md)).

**Pinning an option.** Any option can be fixed with an environment variable named `DATALYST__<SECTION>__<KEY>`, for example `DATALYST__LLM__MODEL=gpt-4.1-mini`. A pinned option wins over the stored value and is locked in the UI; this suits teams that manage configuration in code or a secret manager. Precedence: environment variable, then the value saved in the UI, then default.

**Seeing the effective configuration.**

- In the UI: **Settings → Advanced → Download config** (every option, its value and where it comes from) or **Download .env** (only changed options, as `DATALYST__*` variables).
- From the command line:

```bash
datalyst config list --include-sources
```

```bash
datalyst config get-value llm model
```

Secrets are always shown as `< hidden >`. `datalyst config options` lists every option with its environment variable and description.

## LLM providers

| Provider | Setting `llm.provider` | Notes |
|---|---|---|
| OpenAI | `openai` | API key needed |
| Anthropic | `anthropic` | API key needed |
| Google Gemini | `google_genai` | API key needed |
| Groq | `groq` | API key needed; e.g. `openai/gpt-oss-20b` |
| Ollama | `ollama` | Runs locally, no key |
| LM Studio | `lmstudio` | Defaults to `http://localhost:1234/v1` |
| vLLM | `vllm` | Defaults to `http://localhost:8000/v1` |

Any other OpenAI-compatible server works with `openai` plus a base URL. Background descriptions can use a separate, cheaper model (**Descriptions** section), and meaning-based search needs an embedding model (**Embeddings** section: `openai` + `text-embedding-3-small`, `google_genai` + `gemini-embedding-001`, or `ollama`). Use a self-hosted model if no data may leave your network.

## Using Datalyst

The web app opens on a chat: ask a question, or attach CSV, Excel or Parquet files with **+** and ask about them straight away. Your earlier chats are on the left. A chat takes one message at a time: the box is locked until the answer is there, or until you press **Stop**. Each answer shows the result as a chart with a sentence that sums it up, a table, or a single number. Under it are icons for right or wrong, listen, and download as CSV; **…** holds the query, how it was answered, and, for admins, **Save as example**, so that similar questions reuse the query.

Everything else is under **Settings**, in the menu with your name:

- **Data:** the data you can ask about. **Add data** uploads your own CSV, Excel, Parquet or SQLite file, which only you and the admins can see. Admins also connect databases here (the connection is tested first), sync them, choose what may be sent to the AI model, and choose who can use them.
- **Memory:** what Datalyst remembers about you; add or forget items.
- **Connect AI tools:** connect ChatGPT, Claude, Gemini, Codex and others by signing in, or with an access token (see [Connect AI tools (MCP)](#connect-ai-tools-mcp)).

Admins also see:

- **People:** add users, block or unblock them, make them admins, set a new password, or remove them.
- **AI model:** the model that answers, its key, and embeddings.
- **Activity:** everyone's questions, traces and logs.
- **Advanced:** every other option, as described above.

Only admins can change anything shared: data sources, users and settings. Accounts use email and password, hashed with Argon2. Blocking a user, or changing their password or role, ends their sessions at once.

Errors never show internals: people see a short message, and the details (with a reference id matching the API's `x-request-id`) go to the server logs.

Everything the UI does goes through a REST API, so other tools can use it too; the API service serves interactive docs at `/docs`.

## Command line

The `datalyst` command starts the services and covers the few tasks an operator needs without the UI:

| Command | What it does |
|---|---|
| `datalyst api` | Runs the HTTP API (`--host`, `--port`, `--workers`). |
| `datalyst worker` | Runs the background sync worker until stopped; `--once` processes queued jobs and exits. |
| `datalyst mcp` | Runs the MCP server over stdio for one user, with the access token in `DATALYST_ACCESS_TOKEN`. |
| `datalyst migrate` | Creates or upgrades the metastore tables. |
| `datalyst config list / get-value / options` | Shows the effective configuration. |
| `datalyst reset-password <email>` | Sets a password when nobody can sign in. |

## Memory

Datalyst has two kinds of memory, both private to each user.

**Chat memory.** Every question belongs to a chat. When you ask a follow-up ("and only the paid ones?", "same but by month"), the assistant sees the earlier questions of the chat with the queries it ran, so it builds on them. On the Ask page the chat picker lists your earlier chats; open one days later and carry on, or delete it. The assistant sees the last six questions of a chat (`memory.turns`). It also sees the first rows of earlier results, but only for sources whose data policy allows rows to be sent to the model; for the other policies it sees the query and the row count only.

**Instructions.** You can tell the assistant how to answer, in the question or in a message of its own: which table or column to use ("take the country from `cust_addr`"), or how to work something out ("net revenue is the total minus a 10% fee"). An instruction holds for the rest of the chat, also when it came with a question or that question failed; a newer one replaces an older one, and it comes before glossary terms and verified examples. If you name a table or column that does not exist, Datalyst says so instead of using another one. Instructions can never make it change data. To keep one for every chat, say "remember that…". Formulas are then kept exactly as you typed them, up to 1,000 characters.

**Long-term memory.** Definitions and preferences are kept across every chat. Say it in a chat ("remember that revenue means paid orders", "from now on show amounts in EUR", "forget the EUR thing") or add it on the Memory page. A memory can apply to every data source or to one, and is shown to the assistant on every later question. Only messages that sound like a lasting statement are sent to the model for a closer look, so ordinary questions cost nothing extra; memories that look like secrets (passwords, keys, card numbers) are never saved, whether said in a chat or typed on the Memory page, and Datalyst says so (what is typed in a chat still stays in that chat). Each user keeps up to 50 memories (`memory.max_items`); when full, the oldest one the assistant learned itself is replaced, and anything the user added is never dropped without them.

Admins can switch memory off (`memory.enabled`) or stop the assistant from saving things on its own (`memory.learn`) under Advanced. Removing a user removes their chats and memories.

## Voice

Press the microphone in the chat box, speak, and send. Datalyst shows what it heard, and answers it like a typed question. **Listen** under an answer reads a short summary; for a chart it says how the numbers moved, with the highest and the lowest. Turn on **Read answers aloud** above the chat to have answers to spoken questions read by themselves. It starts off in every session, and each session has its own choice. While an answer is read, the box and the microphone are locked; **Stop** under the answer ends it.

- **Setup.** With OpenAI or Groq as the question model it works at once, with the same key. Otherwise choose a speech-to-text provider under Advanced: `openai`, `groq`, or `local` for any OpenAI-compatible server, so that recordings stay on your network. Turn it off with `voice.enabled`.
- **Privacy.** A recording goes to that provider with the source's table names and business terms, which help it spell them, and is not kept by Datalyst. Answers are read by the browser itself, with a voice on the user's computer when it has one.
- **Browsers** only allow the microphone over HTTPS or on `localhost`. Questions can be in any language the model knows; summaries are read in English.

## Uploaded files

Everyone can upload CSV files (`.csv`, `.tsv`, `.txt`) Excel workbooks (`.xlsx`, `.xlsm`) and Parquet files (`.parquet`, `.parq`, `.pq`). Use **Add data** under **Settings → Data**, or **+** in a chat. Each CSV or Parquet file becomes a table named after the file, so several files in one source can be joined. A workbook with one sheet is named after the file; a workbook with several sheets gives one table per sheet, named after the sheet (hidden and empty sheets are skipped). Datalyst reads the types once (numbers, dates, text, yes/no), cleans the column names, keeps the data as Parquet in the folder set by `files.dir` and answers questions with DuckDB. Uploading a file with the same name replaces that table. A source can be given any name; it is kept in a simple form that AI tools can pass around, so "Sales 2024" becomes `sales-2024`.

In the chat, the **+** button next to the question box attaches CSV, Excel or Parquet files, as in ChatGPT or Claude: the files are read at once and can be asked about in the same message. They go to the user's personal source (shown as "My uploads"), which is made the first time; attaching more files adds tables to it, so files can be combined. It does not count toward the per-user source limit, but it follows the upload on/off switch and the file size limit.

A user's upload is private: only that user and the admins can see or use it, and the user can add, replace and remove its files or delete it, but cannot share it or change anything else. An admin can share it with others from the Data sources page. An admin's own upload is open to everyone by default. Admins can turn user uploads off (`files.user_uploads`) or limit how many uploaded sources one user can have (`files.max_user_sources`, 10 by default) on the Settings page, under Advanced. Removing a user deletes their private uploads.

For Excel, title lines above the table are skipped, error cells such as `#DIV/0!` become empty, and a formula is read as the value Excel last saved with it (a workbook written by a program that never calculated its formulas has empty cells there). Old `.xls` files must be saved as `.xlsx` first.

Parquet files keep their own types. A compression name in the file name is dropped (`sales.snappy.parquet` is the table `sales`). A few kinds of column are changed so every page, chart and AI model can use them:

- lists, structs and maps become JSON text, still queryable with DuckDB's JSON functions (`json_extract_string`, `json_each`);
- timestamps with a time zone become UTC timestamps, so every server reads the same values;
- second, millisecond and nanosecond timestamps (including Spark's legacy INT96) become ordinary timestamps;
- binary columns that hold only text, as older Spark and Hive jobs write strings, become text; real binary data stays binary;
- empty and other unusual columns become text.

Encrypted Parquet files, files cut off during a download, and files that would unpack to more than 20 GB are refused with a message saying so.

**SQLite databases** (`.sqlite`, `.sqlite3`, `.db`, `.db3`) can be uploaded too. Each one is a source of its own, kept as it is, so its keys and views keep working; it can't be attached in a chat. The upload is a copy: use **Replace** on the source to bring in newer data, and close the program that uses the file first, or its latest changes may be missing. Damaged and encrypted files are refused. To ask about a SQLite file that a program on the server keeps changing, connect to it instead (see [docs/deployment.md](docs/deployment.md#sqlite-files-on-the-server)).

SQLite has no date type and accepts any type name, so Datalyst looks at the stored values to tell the AI model what a column really holds.

Questions can read only the uploaded tables: DuckDB is locked to the source's own folder, with file, network and extension access switched off, and queries that call file functions are refused before they run. The API and every worker must see the same folder (the deployment compose file shares one volume between them).

## How it understands your data

Datalyst is built for databases with hundreds or thousands of tables, including badly documented ones.

- **Schema catalog.** Each database's structure is read once and stored in the metastore, shared by every user and process. Questions read it from there, not from the database. Each process keeps an in-memory copy and reloads it only when the catalog version changes.
- **Staying in sync.** The worker checks every source on its own interval (5 minutes by default, set per source). A check is one query that hashes each table's columns, types, keys and comments; only tables whose hash changed are re-read. Added, altered and removed tables are logged, and descriptions of changed tables are marked stale for review. Several workers can run at once: jobs are claimed with `FOR UPDATE SKIP LOCKED`, failed jobs retry with backoff, and jobs left by a stopped worker are picked up again.
- **Profiling.** The worker profiles each table from Postgres statistics (for MySQL, SQL Server and Oracle it uses a bounded sample; ClickHouse counts the values itself; MongoDB has no fixed columns, so its fields are read from the oldest and newest documents) and a small sample: null rate, distinct count, value range, examples, and a detected meaning such as email, URL, phone, UUID, country or currency code, yes/no flag, category, money, money in cents, percent, JSON (with its keys), or a date stored as text with its format (for example `YYYYMMDD`). Values of low-cardinality columns are indexed for trigram search, so words in a question can be matched to real values.
- **Relationship inference.** Many databases declare no foreign keys. Datalyst proposes joins from column naming (`cust_ref` to `cust_mstr.cust_id`, `mgr_emp_id` to `emp.emp_id`) and confirms each by checking that sampled values exist in the parent column. Each join gets a confidence; those at 0.8 or above are used. Declared keys are never overridden, and a join an admin rejects stays rejected. On the 40-table test database with no declared keys, it recovers all 42 true joins with no false ones.
- **AI descriptions.** For undocumented tables, the worker asks the LLM to describe each table and column from the evidence above: what a row is, units, likely meanings of codes, synonyms and example questions. Human-written text always wins over database comments, which win over AI text. A table is described again only when its evidence changes. Per source, admins choose what may be sent: statistics, common values and 5 sample rows; statistics only; or names only.
- **Finding the right tables.** Candidate tables come from several signals fused by rank: keyword search over names, descriptions and synonyms; meaning search over embeddings; tables whose values match words in the question; tables used by similar verified examples; and glossary terms. With many candidates the LLM picks the ones it needs, and the join graph adds the tables that connect them. Follow-up style questions are first rewritten into clear ones.
- **Checking before running.** Every table and column in a generated query is checked against the catalog; an unknown name goes back to the model with a "did you mean" suggestion before anything runs.
- **Self-healing.** If a query fails because a table or column no longer exists, Datalyst re-syncs the schema on the spot and retries.

```
question ──► rewrite ──► retrieve ──► select (many candidates) ──► generate
                                                                      │
          answer ◄── execute ◄── validate (safety + catalog) ◄────────┘
                        │             │ error: back to generate with the reason
                        └── table or column gone: re-sync, retry once
```

## Tracing and logs

Every question, query and background job is recorded as an [OpenTelemetry](https://opentelemetry.io) trace. **Settings → Activity → Traces** lists them; selecting one shows:

- a timeline of its steps: rewriting the question, finding and picking tables, writing, checking and running the SQL, repairs;
- each AI call with the model, token counts, finish reason and (if allowed) the messages sent and the reply;
- each database query with its SQL and row count;
- the log lines written while it ran.

Under every answer, **… → How it was answered** opens the same view. Users see their own traces, linked from **Connect AI tools**; admins see everyone's, background jobs, and **Logs** with warnings and errors from the API and workers. Users don't see error internals (exception messages and stack traces): they can include provider responses or hostnames, so only admins see them, as with API errors.

Traces and logs are stored in the metastore, so nothing else has to be installed. The **Tracing** settings switch tracing off, leave out the AI messages (`tracing.record_prompts`), and set how long traces are kept (`tracing.keep_days`, 14 days by default; the worker deletes older ones).

To also send traces to Jaeger, Grafana Tempo, Honeycomb or another OpenTelemetry collector, install the `otlp` extra and use the standard OpenTelemetry variables:

```bash
pip install 'datalyst[otlp]'
export OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318
```

Spans follow the OpenTelemetry conventions (`gen_ai.*` for AI calls, `db.*` for queries), so those tools show them as LLM and database spans.

## Connect AI tools (MCP)

Datalyst is also an [MCP](https://modelcontextprotocol.io) server, so ChatGPT, Claude, Gemini, Codex, Cursor, VS Code and other AI tools can ask it questions directly. A tool acts as the user who connected it: it sees only the data sources that user can use, and every question it asks is kept and traced (**See what was asked** on the **Connect AI tools** page shows them).

**Tools offered:**

| Tool | What it does |
|---|---|
| `list_sources` | The data sources the user can query. |
| `describe_source` | Tables and columns of a source, with keys, joins and descriptions; paged and searchable. Example values are left out when the source's AI data policy is *names only*. |
| `ask` | Answers a question in plain English: the SQL, the rows and a trace id. Pass `conversation_id` to ask a follow-up. |
| `run_sql` | Runs a read-only `SELECT`, checked by the same [safety](#safety) layers as everything else. |

**Connect a tool by signing in (OAuth):** give the tool the server address. It opens a Datalyst page where the user signs in and allows it; no token to copy. The **Connect AI tools** page has the steps for each tool.

| Tool | Reaches Datalyst from |
|---|---|
| ChatGPT, Claude (web, desktop and mobile connectors), Gemini app | The internet: Datalyst needs a public `https` address (see [docs/deployment.md](docs/deployment.md#ai-tools)) |
| Codex, Claude Code, Antigravity | The user's computer: any address that computer can open works |

**Connect a tool with an access token**, for tools that can't sign in and for scripts:

1. In the web app open **Connect AI tools**, name a token (for example "Claude Code on my laptop") and choose when it expires.
2. Copy the token; it is shown once.
3. Paste the setup the page shows for your tool. For Claude Code:

```bash
claude mcp add --transport http datalyst https://datalyst.example.com/mcp --header "Authorization: Bearer <your-access-token>"
```

The server address is the site address plus `/mcp` (locally, `http://localhost:8000/mcp`). If AI tools reach Datalyst under another address than the browser does, set `DATALYST_UI_MCP_URL` on the UI so the page shows the right one.

Tools that only start local commands can run `datalyst mcp` instead, with the token in `DATALYST_ACCESS_TOKEN` and the same metastore settings as the API.

**Security:**

- Access tokens work only for MCP; the REST API refuses them. Sign-in tokens from the web app don't work for MCP.
- Only a SHA-256 fingerprint of each token is stored. Each user can have 20 tokens; each expires after at most `mcp.token_max_days` days (365 by default).
- Tokens are checked on every request, so revoking one, blocking the user, or changing their role or data source access takes effect at once. Deleting a user deletes their tokens.
- Signing in follows OAuth 2.1: PKCE is required, codes work once and for 5 minutes, access tokens last an hour, and refresh tokens are replaced at each use. Reusing an old code or refresh token disconnects the app. Tokens and codes are stored only as hashes.
- The approval page always asks for the password and names the address the user is sent to, because apps choose their own names. Users disconnect their apps on the **Connect AI tools** page, admins anyone's; changing a password or blocking the user disconnects them too.
- Users revoke their own tokens on the **Connect AI tools** page; admins can see and revoke everyone's.
- The **AI tools** settings switch MCP off (`mcp.enabled`) or only signing in (`mcp.oauth_enabled`), and cap the rows returned to an AI tool (`mcp.max_rows`, 200 by default).

## Safety

Datalyst never needs write access, and it does not trust the model to behave. Every query passes three independent layers:

1. **Query validation.** The SQL is parsed into a syntax tree with [sqlglot](https://github.com/tobymao/sqlglot). Only a single `SELECT` (or `UNION`/`INTERSECT`/`EXCEPT`) statement is allowed. Writes, DDL, `COPY`, `SET`, locking, transaction control and dangerous functions (`pg_sleep`, `pg_read_file`, `dblink`, `set_config` and others) are rejected before reaching the database. MongoDB queries are parsed by a small reader of plain values: they are never run as JavaScript, and `$out`, `$merge`, `$where` and `$function` are refused.
2. **Read-only sessions.** Every connection is opened read-only (SQL Server has no such setting, so there every query is rolled back instead; on Oracle each query runs in a read-only transaction; ClickHouse gets the `readonly` setting with each query; MongoDB only gets pipelines made of stages known to read; a SQLite file is opened read-only and can't open other files or load extensions), each query has a statement timeout, and results are capped (**Queries** settings).
3. **Read-only database role.** Connect with a login that only has `SELECT`:

```sql
CREATE ROLE datalyst_ro LOGIN PASSWORD '<choose-a-password>';
GRANT CONNECT ON DATABASE your_db TO datalyst_ro;
GRANT USAGE ON SCHEMA public TO datalyst_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO datalyst_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO datalyst_ro;
ALTER ROLE datalyst_ro SET default_transaction_read_only = on;
```

If one layer has a gap, the next one still blocks the write.

## Development

Requirements: Python 3.12+, [uv](https://docs.astral.sh/uv/) and Docker.

```bash
uv sync --all-extras
```

Start the development Postgres (also the metastore), MySQL, SQL Server, Oracle, ClickHouse and MongoDB used by the tests (SQL Server and Oracle need about 2 GB of memory each):

```bash
docker compose up -d
```

```bash
cp .env.example .env
```

Create the tables, then start the services, each in its own terminal:

```bash
uv run datalyst migrate
```

```bash
uv run datalyst api --port 8000
```

```bash
uv run datalyst worker
```

```bash
DATALYST_UI_API_URL=http://localhost:8000 uv run streamlit run ui/app.py
```

Run the tests. Integration tests create throwaway databases on the development Postgres, MySQL, SQL Server, Oracle, ClickHouse and MongoDB, including sample databases loaded from `tests/fixtures`, and drop them afterwards:

```bash
uv run pytest
```

To test against another database version, point the sample databases at it; the metastore stays on the development Postgres. CI runs every supported version this way.

```bash
docker run -d --rm -p 5435:5432 -e POSTGRES_USER=datalyst -e POSTGRES_PASSWORD=datalyst postgres:13
DATALYST_TEST_SOURCE_POSTGRES_URL=postgresql://datalyst:datalyst@localhost:5435/datalyst uv run pytest tests/integration
```

```bash
docker run -d --rm -p 3308:3306 -e MARIADB_ROOT_PASSWORD=datalyst mariadb:11.4
DATALYST_TEST_MYSQL_URL=mysql://root:datalyst@127.0.0.1:3308 uv run pytest tests/integration -k mysql
```

```bash
docker run -d --rm --platform linux/amd64 -p 14331:1433 -e ACCEPT_EULA=Y -e 'MSSQL_SA_PASSWORD=Datalyst-Passw0rd!' mcr.microsoft.com/mssql/server:2019-latest
DATALYST_TEST_SQLSERVER_URL='sqlserver://sa:Datalyst-Passw0rd!@127.0.0.1:14331' uv run pytest tests/integration -k sqlserver
```

Lint and format:

```bash
uv run ruff check . && uv run ruff format .
```

### Project layout

```
src/datalyst/
├── core/          models, interfaces and exceptions
├── connectors/    data source implementations and the connector registry
│   ├── postgres/  connection pool, introspection, profiling queries, query validator
│   ├── mysql/     connections, introspection, profiling queries, query validator
│   ├── sqlserver/ connections, TLS checks, introspection, profiling queries, query validator
│   ├── oracle/    Oracle Database: read-only transactions, dictionary views, TLS
│   ├── clickhouse/ ClickHouse: standard SQL settings, sampling across a table
│   ├── mongodb/   MongoDB: shell query parser, field checks, fields found from documents
│   ├── sqlite/    SQLite files: locked-down connections, introspection, uploads
│   └── files/     uploaded CSV, Excel and Parquet files: import to Parquet, DuckDB queries, locked-down validator
├── metastore/     Postgres metastore: migrations and repositories
├── sync/          background worker, job handlers, incremental sync
├── enrichment/    profiling, relationship inference, AI descriptions, embeddings
├── catalog/       schema snapshots, retrieval, SQL reference checks
├── llm/           chat and embedding model factories for all providers
├── agent/         LangGraph agent, prompts and response parsing
├── services/      analyst, questions, auth, settings and the per-source registry
├── api/           FastAPI app, routers, auth dependencies, error mapping
├── security/      password hashing, sign-in tokens, permissions
├── mcp_server/    MCP server: tools, access-token authentication, HTTP and stdio transports
├── telemetry/     OpenTelemetry tracing, AI call spans, span and log storage
├── bootstrap.py   wires the pieces together
├── config.py      startup settings and the runtime option registry
└── cli.py         service and operator commands
ui/                Streamlit web UI (talks only to the API)
deploy/            production compose file, Caddy config, env template
docs/              deployment guide
tests/             unit and integration tests, sample databases in fixtures/
Dockerfile         one image for the API, worker and UI
docker-compose.yml the development Postgres, MySQL, SQL Server, Oracle, ClickHouse and MongoDB
```

New data sources plug in by implementing the `DataSource` interface and registering a URL scheme with `@register_connector`.

## Roadmap

- Evaluations: a golden dataset of questions with reference queries, scored on execution accuracy and safety
- Single sign-on (OIDC)
- More data sources: Parquet, MongoDB, Cassandra and others

## Contributing

Issues and pull requests are welcome. Please run the tests and ruff before opening a pull request.
