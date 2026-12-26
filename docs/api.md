# API and commands

Everything in the web app goes through this HTTP API, so you can script all of it. A few things are only in the API: [teaching Datalyst about your data](#teach-it-about-your-data).

[Deployment](deployment.md#4-or-set-it-up-from-a-script) has a complete script that sets up a new installation.

## Basics

The API is at the same address as the web app, under `/api`. Send and receive JSON, except for file uploads.

Sign in to get a token, and send it with every request:

```bash
SITE=https://datalyst.example.com
TOKEN=$(curl -sf $SITE/api/auth/login --json '{"email": "you@example.com", "password": "YOUR-PASSWORD"}' | jq -r .access_token)
curl -sf $SITE/api/sources -H "Authorization: Bearer $TOKEN"
```

The token lasts 8 hours. Access tokens made for AI tools don't work here: they only open `/mcp`.

An error looks like this. The API's log has the `reference` as `id=...`, with the person and the reason:

```json
{"error": {"type": "NotFoundError", "message": "This chat was deleted. Start a new one.", "reference": "5f0c9a1b2c3d"}}
```

| Status | Means |
|---|---|
| 400 | Something in the request or the settings is wrong, or the query was refused as unsafe |
| 401 | Not signed in, the sign-in has ended, or too many wrong passwords |
| 403 | Not allowed for this person |
| 404 | Doesn't exist, or is a chat, answer or memory of someone else |
| 405 | The address doesn't take this kind of request |
| 411 | An upload without a `Content-Length` header |
| 413 | The file or request is too large |
| 422 | A field is missing or invalid, or the database refused the query |
| 429 | Too many people are signing in at this moment: try again |
| 507 | The server's disk is full, so a file could not be stored |
| 502, 503 | The AI model, the database or the metastore can't be reached, or a usage limit is reached |

On the server, `http://localhost:8000/docs` shows every field of every request, and `/openapi.json` is the same for programs. With Docker, that port is only open inside the container unless you use [your own proxy](https.md#nginx).

## Endpoints

"Who" is who may call it. *Owner* is the person who uploaded the files; admins may always.

### Sign-in

| Request | Does | Who |
|---|---|---|
| `GET /api/auth/setup` | Says whether the first admin still has to be created | Anyone |
| `POST /api/auth/setup` | Creates the first admin: `email`, `password`, `name`. Works once | Anyone |
| `POST /api/auth/login` | Signs in: `email`, `password` | Anyone |
| `POST /api/auth/logout` | Signs out: the token stops working everywhere | Everyone |
| `GET /api/auth/me` | Who you are, what you may use, and which features are on | Everyone |
| `POST /api/auth/password` | Changes your password: `current_password`, `new_password`. Every sign-in ends, this one too | Everyone |

### Questions

| Request | Does | Who |
|---|---|---|
| `POST /api/ask` | Answers `question` from the source it belongs to ([below](#ask-without-choosing-a-source)). Optional: `source_id`, `conversation_id` | Everyone |
| `POST /api/sources/{source_id}/ask` | Answers `question`. Send the `conversation_id` of an earlier answer to follow up | Everyone |
| `POST /api/sources/{source_id}/query` | Runs one read-only query: `sql` | Everyone |
| `POST /api/sources/{source_id}/transcribe` | Turns a recording (form field `audio`) into text | Everyone |
| `POST /api/transcribe` | The same before a source is chosen | Everyone |
| `POST /api/read-aloud` | A `text` of up to 1,000 characters as sound (WAV), read by the natural voice and sent while it is still being read, so the length in its header is not the real one. `speaker` is optional: one of those in [Settings](settings.md) | Everyone |
| `GET /api/examples` | Saved examples of all your sources, to suggest. `limit` is 10 unless you say | Everyone |
| `GET /api/history` | Your questions. Admins can add `everyone=true` or `user_id` | Everyone |
| `GET /api/history/{entry_id}` | One of them | Everyone |
| `POST /api/history/{entry_id}/feedback` | Marks an answer right (`"value": 1`) or wrong (`-1`), with an optional `note` | Everyone |
| `POST /api/history/{entry_id}/promote` | Saves an answer as an example | Admins |

### Chats and memories

| Request | Does | Who |
|---|---|---|
| `GET /api/conversations` | Your chats | Everyone |
| `GET /api/conversations/{conversation_id}` | One chat with its questions and queries | Everyone |
| `PUT /api/conversations/{conversation_id}` | Renames it: `title` | Everyone |
| `DELETE /api/conversations/{conversation_id}` | Deletes it | Everyone |
| `GET /api/memories` | What Datalyst remembers for you | Everyone |
| `POST /api/memories` | Adds `text`, for one `source_id` or all | Everyone |
| `PUT /api/memories/{memory_id}` | Changes its `text` | Everyone |
| `DELETE /api/memories/{memory_id}` | Deletes one | Everyone |
| `DELETE /api/memories` | Deletes all of yours | Everyone |

### Data sources

| Request | Does | Who |
|---|---|---|
| `GET /api/sources` | The sources you may use | Everyone |
| `POST /api/sources` | Adds a database ([below](#add-a-database)) | Admins |
| `POST /api/sources/test-connection` | Tries a `connection` without saving it | Admins |
| `GET /api/sources/{source_id}` | One source | Everyone |
| `PATCH /api/sources/{source_id}` | Changes `url` or `connection`, `include_schemas`, `llm_data_policy`, `sync_interval_seconds` | Admins |
| `DELETE /api/sources/{source_id}` | Removes it from Datalyst, with everyone's chats, questions and memories about it. Your database isn't touched | Owner |
| `GET /api/sources/{source_id}/connection` | How it connects, without secrets | Admins |
| `GET /api/sources/{source_id}/access` | Who may use it | Admins |
| `PUT /api/sources/{source_id}/access` | Sets it: `open_to_all`, which is required, and `user_ids` and `group_ids`. To let only some people use it, send `"open_to_all": false` with the complete lists. Without `user_ids`, no single person is picked; without `group_ids`, the groups stay as they are. With `known_user_ids` and `known_group_ids`, the lists you chose from, changes that others made since are kept. Whoever uploaded it can always use it | Admins |
| `GET /api/sources/{source_id}/status` | Background jobs, recent structure changes and running workers | Admins |
| `POST /api/sources/{source_id}/sync` | Checks for changes now | Admins |
| `POST /api/sources/{source_id}/describe` | Describes tables that need it. `?force=true` does all again | Admins |

### Google Sheets

| Request | Does | Who |
|---|---|---|
| `POST /api/sources/google-sheets` | Makes a source from sheets: `name`, `links`, `service_account_key` (the JSON key as text, for private sheets), `llm_data_policy`, `open_to_all` | Everyone |
| `GET /api/sources/{source_id}/google-sheets` | The sheets, their tables, and when they were fetched | Owner |
| `PUT /api/sources/{source_id}/google-sheets` | Sets `links` and `service_account_key`. Without a key, the stored one stays; an empty one removes it | Owner |
| `POST /api/sources/{source_id}/google-sheets/refresh` | Fetches them now | Owner |

### S3 buckets

| Request | Does | Who |
|---|---|---|
| `POST /api/sources/s3` | Makes a source from a bucket: `name`, `bucket`, `folder`, `region`, `endpoint` (for storage other than Amazon's), `sign_in` (`keys`, `server` or `none`), `access_key`, `secret_key`, `llm_data_policy`, `open_to_all` | Admins |
| `GET /api/sources/{source_id}/s3` | The bucket, the tables, the PDFs to check, and files that couldn't be read. After a change to another place, `has_earlier_tables` is true until the new files are here | Admins |
| `PUT /api/sources/{source_id}/s3` | Sets another bucket or sign-in. Without `secret_key`, the stored one stays | Admins |
| `GET /api/sources/{source_id}/s3/pdf` | The PDF with this `key`, to read its tables with `POST /api/pdf/tables` | Admins |
| `POST /api/sources/{source_id}/s3/pdf` | Adds the approved tables. Form fields: `key`, `version` (as listed), and `file` with the tables as JSON | Admins |

Files are fetched in the background. `POST /api/sources/{source_id}/sync` looks for changes now.

### Files

| Request | Does | Who |
|---|---|---|
| `POST /api/sources/upload` | Makes a source from a file. Form fields: `name`, `file`, `llm_data_policy`, `open_to_all` | Everyone |
| `POST /api/sources/personal/files` | Adds up to 10 `files` to your own uploads. `problems` names those that can't be read | Everyone |
| `POST /api/pdf/tables` | The tables in a PDF `file`, to be checked. Stores nothing. Optional: `password`, `pages` (such as `12-40`), `llm_data_policy` (the AI model reads scanned pages only with `rows`; otherwise the server reads them itself) | Everyone |
| `POST /api/pdf/page` | One `page` of a PDF `file` as a JPEG. Optional: `password` | Everyone |
| `GET /api/sources/{source_id}/files` | The tables made from files | Owner |
| `POST /api/sources/{source_id}/files` | Adds a `file`, or replaces the tables of an earlier file with the same name | Owner |
| `DELETE /api/sources/{source_id}/files/{table}` | Removes a table | Owner |
| `GET /api/sources/{source_id}/database` | Size and date of an uploaded SQLite file | Owner |
| `PUT /api/sources/{source_id}/database` | Replaces it with a newer `file` | Owner |

To add tables from a PDF, take the reply of `POST /api/pdf/tables`, correct it, and upload it as a file whose name ends in `.pdf.json`. It holds `{"tables": [{"name", "columns", "rows", "about"}]}`.

### What is known about a source

| Request | Does | Who |
|---|---|---|
| `GET /api/sources/{source_id}/tables` | All tables and columns, with descriptions and joins | Everyone |
| `GET /api/sources/{source_id}/tables/{table}` | One table, and where each description came from | Everyone |
| `PUT /api/sources/{source_id}/tables/{table}/description` | Sets its `description`. `null` goes back to the automatic one | Admins |
| `PUT /api/sources/{source_id}/tables/{table}/columns/{column}/description` | The same for a column | Admins |
| `PUT /api/sources/{source_id}/description` | Sets the `description` of the source as a whole. `null` removes it | Admins |
| `POST /api/sources/{source_id}/suggestions` | Sorts what an admin says about the data (`text`) into descriptions, terms and links. Saves nothing | Admins |
| `POST /api/sources/{source_id}/suggestions/save` | Saves the `descriptions`, `terms` and `links` that were checked: all or none | Admins |
| `GET /api/sources/{source_id}/stale` | Your descriptions of things that have changed since | Admins |
| `GET /api/sources/{source_id}/relationships` | Joins, declared and found | Everyone |
| `POST /api/sources/{source_id}/relationships` | Adds a join: `child` and `parent`, as `table.column` | Admins |
| `PATCH /api/sources/{source_id}/relationships/{relationship_id}` | Sets a join's `status` to `rejected` or `active` | Admins |
| `GET /api/sources/{source_id}/glossary` | Business terms | Everyone |
| `PUT /api/sources/{source_id}/glossary/{term}` | Saves a term: `definition`, and optionally `sql_hint` | Admins |
| `DELETE /api/sources/{source_id}/glossary/{term}` | Deletes it | Admins |
| `GET /api/sources/{source_id}/examples` | Saved examples | Everyone |
| `POST /api/sources/{source_id}/examples` | Saves a `question` with its `sql`. The query must run | Admins |
| `DELETE /api/sources/{source_id}/examples/{example_id}` | Deletes it | Admins |

### People

| Request | Does | Who |
|---|---|---|
| `GET /api/users` | Everyone with an account | Admins |
| `POST /api/users` | Adds a person: `email`, `password`, `name`, `role` (`analyst` for a user, or `admin`) | Admins |
| `PATCH /api/users/{user_id}` | Changes `email`, `name`, `role`, `password`, or `active` (`false` blocks them) | Admins |
| `DELETE /api/users/{user_id}` | Removes a person with their chats, memories and private uploads | Admins |
| `GET /api/groups` | The groups, with the people and data sources of each | Admins |
| `POST /api/groups` | Adds a group: `name`, `user_ids` | Admins |
| `PATCH /api/groups/{group_id}` | Changes `name` or `user_ids`. With `known_user_ids`, the people you chose from, changes that others made since are kept | Admins |
| `DELETE /api/groups/{group_id}` | Deletes a group. Its people lose the access they had only through it | Admins |

### AI tools

| Request | Does | Who |
|---|---|---|
| `GET /api/tokens` | Your access tokens | Everyone |
| `POST /api/tokens` | Makes one: `name`, `days`. The `secret` is shown only now | Everyone |
| `DELETE /api/tokens/{token_id}` | Revokes it | Everyone |
| `GET /api/connections` | Apps you connected by signing in | Everyone |
| `DELETE /api/connections/{connection_id}` | Disconnects one | Everyone |

`/mcp`, `/oauth/*` and `/.well-known/*` are for the tools themselves: see [Connecting AI tools](ai-tools.md).

### Settings and records

| Request | Does | Who |
|---|---|---|
| `GET /api/audit` | Who signed in, and who changed people, groups, access, sources, settings and tokens. Filters: `search`, `limit`; the last `id` as `before` gives the next page | Admins |
| `GET /api/settings` | Every option, its value and where it is set | Admins |
| `PUT /api/settings` | Saves `values`, and puts the options in `reset` back to their defaults | Admins |
| `GET /api/settings/export` | The same as text: `format=ini` or `env`. Secrets are hidden | Admins |
| `POST /api/settings/test` | Makes one small call. `target`: `llm`, `describe`, `embeddings`, `voice` or `reading` | Admins |
| `GET /api/usage` | AI calls and tokens used, by what they were for and by model: answering questions, describing tables, sorting what admins say about their data, reading scanned PDFs. `days` (30) and `source_id` narrow it. Embeddings and speech aren't counted | Admins |
| `GET /api/traces` | Your traces. Admins can add `everyone=true` | Everyone |
| `GET /api/traces/{trace_id}` | One trace with its steps and log lines | Everyone |
| `GET /api/logs` | Recent log lines | Admins |
| `GET /health` | The API runs | Anyone |
| `GET /ready` | The API can answer. 503 when it can't | Anyone |

## Ask without choosing a source

`POST /api/ask` works out which data source holds the answer. The `type` of the reply says what happened.

`answer`: it was sure, or you sent a `source_id` or `conversation_id`. `answer` holds the same as a reply from `POST /api/sources/{source_id}/ask`:

```json
{"type": "answer", "source": {"id": 2, "name": "HR", "kind": "postgresql"}, "answer": {"text": "You have 120 employees.", "query": "SELECT ...", "result": {}, "conversation_id": 31}}
```

`text` says [in plain English](using.md#answers-in-plain-english) what the rows show. It is `null` when that is off or didn't work, so always be ready to show `result` alone.

`suggestion`: it wasn't sure, so nothing was run or saved. `source` is the best guess, or `null` when nothing seems to match. Let the person choose, then send the question again with that `source_id`:

```json
{"type": "suggestion", "question": "How many customers do we have?", "source": {"id": 1, "name": "Shop", "kind": "mysql"}, "alternatives": [{"id": 3, "name": "Helpdesk", "kind": "postgresql"}]}
```

With a `conversation_id`, the question goes to that chat's source. When you can use only one source, it is always that one.

## Add a database

With only an address:

```bash
curl -sf $SITE/api/sources -H "Authorization: Bearer $TOKEN" --json '{
  "name": "Sales",
  "url": "postgresql://datalyst_ro:PASSWORD@db.example.com:5432/sales",
  "include_schemas": ["public"],
  "llm_data_policy": "stats"
}'
```

Everyone can use a new source. With `"open_to_all": false`, only admins can until you [set who may use it](#data-sources). What a user adds is always private to them. With `files.user_uploads` off, only admins can add or replace files and Google Sheets.

For certificates, an SSH tunnel or cloud sign-in, send `connection` in place of `url`:

```json
{
  "name": "Sales",
  "connection": {
    "url": "postgresql://datalyst_ro:PASSWORD@10.0.0.5:5432/sales",
    "tls": {"mode": "verify-full", "ca_cert": "-----BEGIN CERTIFICATE-----..."},
    "ssh": {"host": "bastion.example.com", "port": 22, "user": "tunnel", "private_key": "-----BEGIN OPENSSH PRIVATE KEY-----..."}
  }
}
```

| Part | Fields |
|---|---|
| `tls` | `mode` (`disable`, `require`, `verify-ca`, `verify-full`), `ca_cert`, `client_cert`, `client_key` |
| `ssh` | `host`, `port`, `user`, then `password` or `private_key` with its `passphrase`, and `host_key` |
| `cloud_auth` | `provider` (`aws`, `azure`, `gcp`), and `region` for AWS |

The connection is tested before it is saved. The address formats are in [Connecting databases](databases.md).

## Teach it about your data

Datalyst works these out by itself. When it gets one wrong, an admin can correct it on the **Tables** page, or here. `$AUTH` is `Authorization: Bearer $TOKEN`, and the source is number 1.

Say what a table or column means:

```bash
curl -sf -X PUT $SITE/api/sources/1/tables/public.cust_mstr/description -H "$AUTH" --json '{"description": "One row per customer."}'
```

Or describe much at once, in your own words. The AI model suggests what belongs where:

```bash
curl -sf $SITE/api/sources/1/suggestions -H "$AUTH" --json '{"text": "This is our web shop. Customers has one row per person, and revenue means paid orders only."}'
```

The answer has `descriptions` (without a `table`, it is about the source as a whole), `terms`, `links`, and `not_placed` for what fits nowhere. `current` is what is written there now. Check them, then save the ones that are right:

```bash
curl -sf $SITE/api/sources/1/suggestions/save -H "$AUTH" --json '{"descriptions": [{"table": "public.cust_mstr", "column": null, "text": "One row per person."}], "terms": [{"term": "revenue", "definition": "Paid orders only."}], "links": []}'
```

Define a business term. It is given to the AI model when a question uses it:

```bash
curl -sf -X PUT $SITE/api/sources/1/glossary/revenue -H "$AUTH" --json '{"definition": "Total of paid orders.", "sql_hint": "SELECT sum(amount) FROM orders WHERE status = '"'paid'"'"}'
```

Add a join it didn't find:

```bash
curl -sf $SITE/api/sources/1/relationships -H "$AUTH" --json '{"child": "public.orders.cust_ref", "parent": "public.cust_mstr.cust_id"}'
```

Save a question with its query, to be reused for similar ones. In the web app, **Save as example** does this for an answer:

```bash
curl -sf $SITE/api/sources/1/examples -H "$AUTH" --json '{"question": "How many customers do we have?", "sql": "SELECT count(*) FROM public.cust_mstr"}'
```

## Commands

With Docker, put `docker compose -f deploy/compose.yaml exec api` in front. Without Docker, run `.venv/bin/datalyst` in Datalyst's folder.

| Command | Does |
|---|---|
| `datalyst migrate` | Creates or updates the metastore's tables, and encrypts saved connections with the current secret key |
| `datalyst api` | Runs the API. Options: `--host` (`127.0.0.1`), `--port` (`8000`), `--workers` (`1`) |
| `datalyst worker` | Runs the background worker. `--once` does the waiting jobs, then stops |
| `datalyst mcp` | Offers the MCP tools over standard input and output, for [a local AI tool](ai-tools.md#as-a-local-command) |
| `datalyst reset-password <email>` | Sets a new password, and ends that person's sessions |
| `datalyst config list` | Shows the settings in use. Options: `--section`, `--include-sources`, `--include-descriptions`, `--env` |
| `datalyst config get-value <section> <key>` | Shows one, such as `query max_rows` |
| `datalyst config options` | Lists every option with its variable |

`api`, `worker` and `mcp` also take `--log-level`, such as `debug` or `warning`.

The web app is started with `streamlit run ui/app.py`.
