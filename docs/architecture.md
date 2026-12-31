# Architecture

How Datalyst is built, what each part does, and what happens when a part fails. To install it, start with [Deployment](deployment.md).

- [The parts](#the-parts)
- [From question to answer](#from-question-to-answer)
- [Learning your data](#learning-your-data)
- [The metastore](#the-metastore)
- [Connectors](#connectors)
- [Security](#security)
- [AI tools (MCP)](#ai-tools-mcp)
- [Settings](#settings)
- [Traces and logs](#traces-and-logs)
- [When something fails](#when-something-fails)
- [Scaling](#scaling)
- [Where the code is](#where-the-code-is)

## The parts

```mermaid
flowchart TD
    browser([Browser]) --> proxy[Proxy]
    tools([AI tools]) --> proxy
    proxy --> ui[Web app]
    proxy --> api[API]
    ui --> api
    api --> meta[(Metastore)]
    worker[Worker] --> meta
    api -->|reads| db[(Your databases)]
    worker -->|reads| db
    api --> llm([AI model])
    worker --> llm
```

| Part | Built with | Does | Keeps state? |
|---|---|---|---|
| Proxy | Caddy, or your own | HTTPS, and sends each path to the API or the web app | Certificates |
| Web app | Streamlit | Pages and charts. Talks only to the API, never to a database | Only the open session |
| API | FastAPI | Sign-in, permissions, answering questions, the MCP server | No |
| Worker | A Python process | Reads your databases in the background and records what it learns | No |
| Metastore | Postgres with `vector` and `pg_trgm` | Everything Datalyst knows, and the queue of background work | Yes |

Uploaded files are the only other state. They are in one folder that the API and every worker must see.

Two ideas shape the rest:

- **Slow work is done ahead.** The worker studies your databases in the background, so a question normally only reads the metastore, then runs one query on your database.
- **The AI model is never trusted.** It only suggests a query, and words for the result. Datalyst's own code decides whether that query runs, and whether the numbers in those words are right.

There is no separate message broker or vector database: Postgres does both jobs. That leaves one thing to run, back up and restore.

## From question to answer

A question from the web app, the API or an AI tool takes the same path:

1. The API identifies the person and checks that they may use the data source.
2. `QuestionService` finds or creates the chat. If the message asks to remember or forget something, it updates the person's memories.
3. `AnalystRegistry` returns the analyst for that source: a connection pool, the known tables and the agent. Each API process keeps it, and builds a new one when the connection or the settings change.
4. The agent, a [LangGraph](https://langchain-ai.github.io/langgraph/) graph, does the steps below.
5. The question, query and outcome are saved in the history, and in a chat also the text of the answer, until the chat is deleted. Result rows aren't, except a short preview of the first 3 for follow-up questions, and only when the source's [policy](using.md#what-the-ai-model-sees) is `rows`.

```mermaid
flowchart TD
    start([Question]) --> rewrite[Rewrite]
    rewrite --> retrieve[Find tables]
    start --> retrieve
    retrieve --> select[Choose tables]
    select --> generate[Write query]
    retrieve --> generate
    generate --> validate[Check]
    validate --> execute[Run]
    validate -->|problem| generate
    execute -->|error| generate
    execute -->|structure changed| heal[Read structure again]
    heal --> generate
    execute --> words[Put in words]
    words --> answer([Answer])
```

| Step | Does | Runs when | Uses the AI model |
|---|---|---|---|
| Rewrite | Turns "and by month?" into a full question, and suggests search words | The source has more than 30 tables | Yes |
| Find tables | Ranks tables (below). A smaller source is shown to the model whole | Always | Only to embed the question, if search by meaning is on |
| Choose tables | Picks the needed ones from the ranked list | Search found more than 12 | Yes |
| Write query | Gets the tables' structure, descriptions, joins, matching values, business terms, similar examples, the chat and the person's memories | Always | Yes |
| Check | Refuses anything but one reading query, and any table or column that isn't in the known structure. Asks the model once to correct a query that would count the same row several times because of a join, once about a month or country that would be in several rows because it is grouped by something else too, once about an average that uses equal values only once, once about an average, median or highest value of single items that is named after whole orders, or a count for each customer that doesn't say which, once about a row before or after that ClickHouse makes up where there is none, and once about a filter that comes from a note on another figure: "only paid orders count as revenue" doesn't change how many orders there are | Always | No |
| Run | Read-only, with a time limit and a row limit | The check passed | No |
| Read structure again | Compares the structure with the database, then tries again | The database says a table or column is missing. Once per question. Not on MySQL, MariaDB or SQL Server: there, the next check by the worker finds the change | No |
| Put in words | Gets the first 30 rows, and facts calculated from all of them. Its text is used only if every number in it is in the data | [Answers in plain English](using.md#answers-in-plain-english) is on, the source's policy is `rows`, and there are rows | Yes |

So a question on a small source normally takes two AI calls, and up to four on a large one, plus one if the [source](#finding-the-data-source) has to be found. A problem in *Check* or *Run* goes back to the model with the reason. There are 3 attempts in all. The model can also decline, for example when the data doesn't hold the answer.

These numbers are [settings](settings.md#choosing-the-tables-a-question-needs).

### Finding the data source

When nobody chose a source, `RoutingService` does, before the steps above:

1. **Only sources the person may use** are considered. With one, that is the one. A follow-up question stays on its chat's source.
2. **Keywords** rank them: BM25 in one index over the names, descriptions and example values of all their tables, the sources' names and descriptions, business terms and saved examples. A source counts, for each word of the question, as much as its best table.
3. **One small AI call** picks from the best 10. It sees names and descriptions of sources and up to 12 tables each, with up to 12 column names per table, never values, and says whether it is sure.

If it is sure, the question goes on and the answer names the source. If not, or if another source could answer as well, nothing is run or saved: the person gets the best guess and the alternatives, and chooses.

Without an AI model, or when it fails, the keywords decide alone. They are sure when the best source matches at least half of the question's words and the next one scores at most 60% of it. An answer from the model that names no source on the list counts as unsure.

All of this reads only the metastore, not your databases. Example values of a source whose [policy](using.md#what-the-ai-model-sees) is `names` aren't used.

### Finding tables

Each of these gives a ranked list of tables:

- **Keywords:** BM25 over the names, descriptions, synonyms and example values of tables and columns.
- **Meaning:** nearest vectors, if an embedding model is set.
- **Values:** words of the question that appear in the data ("Acme" is in `customers.name`), found with trigrams.
- **Business terms** whose query hint names a table.
- **Saved examples** whose question is similar.

The lists are merged with reciprocal rank fusion, so a table that several lists agree on comes first. Tables the person named are always included. Then the tables needed to join the chosen ones are added, up to 3 joins away and 20 tables in all.

If nothing matches, the model gets the most connected tables to choose from, instead of none.

## Learning your data

The worker does everything through a queue of jobs. Each job adds the ones that follow from it:

```mermaid
flowchart TD
    check[check_source] --> sync[sync_tables]
    sync --> profile[profile_table]
    check --> profile
    profile --> infer[infer_relationships]
    infer --> describe[describe_source]
    describe --> one[describe_table]
    one --> embed[embed_source]
    describe --> embed
```

| Job | Does |
|---|---|
| `check_source` | Every 5 minutes, compares a fingerprint of each table's structure with the saved one. Only new and changed tables go on. Tables that disappeared are removed |
| `sync_tables` | Reads columns, types, keys and comments, up to 200 tables at a time |
| `profile_table` | Samples 500 rows: empty values, ranges, common values, and what a column means, such as an email, an amount in cents or a date kept as text. Repeated after 24 hours |
| `infer_relationships` | Finds joins nobody declared. Names suggest them (`cust_ref` and `cust_id`), and a sample of values must confirm them: at least 98% must exist on the other side |
| `describe_source` | Finds tables whose description is missing or out of date |
| `describe_table` | Asks the AI model to describe one table and its columns. A description or comment written by a person always wins |
| `embed_source` | Turns descriptions and saved examples into vectors, if an embedding model is set |

**The queue** is a Postgres table. Workers take jobs with `FOR UPDATE SKIP LOCKED`, so two never get the same one, and a job that is already waiting isn't added twice. A failed job is tried up to 5 times, waiting 10 seconds, then twice as long each time. If a worker dies, another takes over its job after `sync.lease_seconds`, 5 minutes unless changed. The same job never runs twice at once.

A source can be asked about before the worker has finished, or without a worker: the API then reads the structure itself. Profiles, inferred joins and descriptions are missing until a worker runs.

## The metastore

| Holds | Tables |
|---|---|
| People and access | `users`, `source_users`, `user_groups`, `user_group_members`, `source_groups`, `access_tokens`, `oauth_clients`, `oauth_connections`, `oauth_codes`, `oauth_tokens` |
| Data sources | `data_sources` |
| What is known about them | `catalog_tables`, `catalog_columns`, `column_values`, `relationships`, `schema_changes`, `embeddings` |
| What people taught it | `glossary_terms`, `verified_queries` (saved examples), `memories` |
| Chats | `conversations`, `query_history` |
| Background work | `sync_jobs`, `sync_workers` |
| Settings and records | `instance`, `settings`, `settings_version`, `llm_usage`, `traces`, `spans`, `log_records` |

`datalyst migrate` creates and updates the tables. It applies the numbered files in `src/datalyst/metastore/migrations`, all in one transaction and one process at a time: if one fails, nothing changes. The API and the worker refuse to start while a migration is missing.

`llm_usage` counts the calls and tokens used for questions, descriptions and scanned pages. The tokens of one question are also in its trace.

## Connectors

Each kind of database has a folder in `src/datalyst/connectors` with the same two sides:

- **`DataSource`**, for questions: check a query, run it.
- **`CatalogIntrospector`**, for the worker: fingerprints, structure, statistics, samples and value comparisons.

A connector also tells the agent about its dialect, such as how to limit rows, and about traps that give wrong numbers without an error, such as whole numbers that lose their decimals. The rest of Datalyst doesn't know which database it is talking to.

| Database | What makes a query read-only | Time limit set by |
|---|---|---|
| PostgreSQL | Read-only transaction | `statement_timeout` |
| MySQL, MariaDB | Read-only session | `max_execution_time` or `max_statement_time` |
| SQL Server | Nothing in the server: every query is rolled back | The driver |
| Oracle | Read-only transaction | The driver's call timeout |
| ClickHouse | `readonly` sent with each query | `max_execution_time` |
| MongoDB | Only reading commands are ever sent | `maxTimeMS` |
| SQLite | File opened read-only | Interrupted by Datalyst |
| CSV, Excel, Parquet, PDF tables, Google Sheets, S3 buckets | In-memory DuckDB that can open only that source's folder | Interrupted by Datalyst |

CSV, Excel and Parquet files, whether uploaded or fetched from Google Sheets or S3, are converted to Parquet when they arrive. Files are only read: macros and formulas in them are never run. Each CSV, Excel, Parquet or PDF file is opened in a separate process with a time limit and without Datalyst's keys. On Linux (kernel 5.13 or later), that process also can't use the network, start programs, reach other processes or open any other file, so a file made to take it over gets no further. There, DuckDB can reach only the file's own folders, no network and no extensions. Scanned pages are read there too, by a local OCR model (RapidOCR) that is part of the installation. Only the tables a person approves are uploaded. An uploaded SQLite file is kept as it is.

The API and the worker never open such a file, or a table made from one, themselves. Questions about uploads, Google Sheets, S3 buckets and SQLite databases are answered by helper processes that are locked in the same way and can read only that source's folder. (For a SQLite database that another program writes to in WAL mode, they can also write to its folder, because SQLite shares a file with its readers there.) A source has up to 8 helpers, as many as there are questions at the same moment. Each takes about 65 to 120 MB of memory and ends after a minute without a question.

Google Sheets are fetched as Excel files, by the API when they are added and then by the worker, and kept as Parquet like uploads. Questions never wait for Google. A tab that did not change is left alone, so it isn't described again.

The files of a bucket are fetched by the worker only, and only when they are new or changed. Each is kept as Parquet, and the tables are made from those once all files are here. A large bucket takes several jobs of up to 5 minutes. Until the last one ends, the tables stay as they were.

## Security

### Keeping your data unchanged

Three layers must all fail before anything could be written:

1. **The query is parsed**, not searched for words. Only a single reading statement passes. Functions that read files, wait or reach other servers are refused. MongoDB queries are read as plain values and never run as JavaScript.
2. **The connection is read-only**, as in the table above.
3. **The login should be read-only.** You set this up, as shown in [Connecting databases](databases.md). For SQL Server it matters most.

### Who can do what

| | Admin | User |
|---|---|---|
| Ask questions, see their own chats and memories | Yes | Yes |
| Use a data source | All | Those open to everyone, shared with them or with a group they are in, and their own uploads |
| See other people's history and traces | Yes | No |
| Open other people's chats and memories | No | No |
| See the tables, joins and business terms of a source they may use | Yes | Yes |
| Correct descriptions, joins and business terms | Yes | No |
| Manage people, databases and settings | Yes | No |

A group only gives access to data sources, never admin rights. Access adds up: someone keeps a source as long as one group or their own name gives it.

Permissions are checked in the API on every request, so joining or leaving a group counts at once. The web app only hides what a person can't use.

### Signing in

- Passwords are stored as Argon2 hashes. Ten wrong ones in a row from one address lock the account for that address for 15 minutes; 50 from any addresses lock it for everyone.
- Signing in returns a signed token (JWT) that lasts 8 hours. Each request also checks the person in the metastore, so blocking someone or changing a password works at once.
- AI tools get their own tokens, which only open the MCP server.

### Secrets

| Secret | How it is stored |
|---|---|
| Database passwords, certificates, SSH keys | Encrypted with `DATALYST_SECRET_KEY` (Fernet). Without that key, as plain text |
| Passwords, access tokens and app sign-ins | Only as hashes |
| AI model keys, the key that signs sign-ins | Plain text in the metastore. Protect it and its backups |

The API never returns a stored secret.

### What leaves your network

Only what goes to the AI providers you choose ([what the AI model sees](using.md#what-the-ai-model-sees)), answers read by AI tools that people connect, and traces if you set up a collector. With local models and none of the others, nothing does. Datalyst sends no usage data anywhere.

## AI tools (MCP)

The MCP server is part of the API, at `/mcp`, and offers four tools: `list_sources`, `describe_source`, `ask` and `run_sql`. They call the same services as the web app, so permissions, query checks, history and traces are the same.

A tool connects in one of two ways:

- **By signing in (OAuth):** Datalyst is its own authorization server, with automatic registration of apps and PKCE. An app gets a token for 1 hour and renews it.
- **With an access token** that a person creates. It expires after a year at most, unless an admin allows longer.

`datalyst mcp` offers the same tools to a program on the same machine, over standard input and output. [Connecting AI tools](ai-tools.md) has the steps.

## Settings

An option's value comes from the first of these that sets it:

1. An environment variable, such as `DATALYST__LLM__MODEL`. The option is then locked in the web app.
2. The web app, which saves it in the metastore.
3. The default.

Every save raises a version number. The API and the workers look at it every few seconds while in use, and rebuild what depends on it. Nothing needs a restart. [Settings](settings.md) lists every option.

## Traces and logs

Every question and background job is recorded: each step, AI call and query, with times, token counts and log lines. **Query and details → How it was answered** shows it for one answer, and **Activity** lists them all. People see their own, admins see everyone's.

Traces are written in the background, so they don't slow an answer or make it fail. They are kept for 14 days in the metastore. Under **Advanced → Activity records** you can change this, leave out the messages sent to the AI model, or turn recording off; warnings and errors are still kept then.

Questions, answers' queries and chats have no such limit: they stay until the person deletes the chat, or is removed.

They follow the [OpenTelemetry](https://opentelemetry.io) conventions. To also send them to Jaeger, Grafana Tempo or another collector, set this in `deploy/.env`:

```dotenv
OTEL_EXPORTER_OTLP_ENDPOINT=http://your-collector:4318
```

## When something fails

| What fails | What happens |
|---|---|
| The worker | Questions still work with what is already known. The data source's page warns that no worker is running. Work continues when one starts |
| One of your databases | Its questions fail with a clear message and aren't retried by the AI model. Other sources work |
| The AI model | Questions fail with a clear message, and are kept in the chat. A source is chosen by keywords alone. Running queries directly still works |
| The embedding model | Search continues with keywords |
| The metastore | Nothing works until it is back. `/ready` answers 503. The API and the worker then reconnect by themselves |
| The web app | The API and AI tools still work |

An error message carries a reference. The API's log has the details under the same reference.

## Scaling

- **More questions at once:** more API processes (`API_WORKERS`). They share nothing but the metastore and the folder of uploaded files.
- **More or larger databases:** more workers (`WORKER_REPLICAS`).
- **Connections:** each API process and worker opens up to 5 connections to each of your databases, and up to 10 to the metastore. Multiply before you add processes.
- **Large answers:** a query returns at most 1,000 rows, and long values are cut at 100,000 characters. Where the database can cut them, only the start is sent. MySQL, MariaDB and ClickHouse can't always do that, so an answer over 32 MB (for MySQL and MariaDB, a row) is stopped while it is read. A MongoDB document is read whole, which the database limits to 16 MB. An answer with something missing has `truncated` set, and also `more_rows` if rows are missing or `values_cut` if long values are cut.
- **Web app:** one Streamlit process. A person's open page lives in it, so more copies need a proxy that keeps each person on the same copy.

## Where the code is

| Folder | Holds |
|---|---|
| `src/datalyst/api` | HTTP routes, error messages, request limits |
| `src/datalyst/services` | What the API and the MCP server both use: questions, choosing the data source, sorting what admins say about their data, sign-in, OAuth, settings, memory |
| `src/datalyst/agent` | The steps from question to answer, and the prompts |
| `src/datalyst/catalog` | The known structure of a source, and finding tables |
| `src/datalyst/connectors` | One folder per database, plus TLS, SSH tunnels and cloud sign-in |
| `src/datalyst/sync` | The worker and its jobs |
| `src/datalyst/enrichment` | Profiles, inferred joins, descriptions, vectors |
| `src/datalyst/metastore` | Migrations, and one repository per group of tables |
| `src/datalyst/llm` | AI models, embeddings, speech to text, and reading aloud |
| `src/datalyst/pdf` | Finding the tables in a PDF ([more](#tables-in-a-pdf)) |
| `src/datalyst/mcp_server` | The MCP tools |
| `src/datalyst/security` | Password hashes, tokens, encryption, permissions |
| `src/datalyst/telemetry` | Traces and logs |
| `src/datalyst/core` | Shared models, interfaces and errors |
| `src/datalyst/config` | Every option |
| `src/datalyst/bootstrap` | Puts the parts together |
| `ui` | The web app |

### Tables in a PDF

`read_pdf` in `reader.py` runs these steps. Each folder does one of them:

| Step | In `src/datalyst/pdf` | Does |
|---|---|---|
| 1 | `worker_client.py`, `worker.py` | Starts the separate, locked process that opens the file |
| 2 | `opening` | Opens the PDF, turns pages upright, tells text pages from scans |
| 3 | `scan` | Reads the words and lines on a scanned page |
| | `ai_model` | Lets the AI model read it instead, if an admin allows that |
| 4 | `layout` | Finds the tables among the words and lines of a page |
| 5 | `drafts` | Joins pages, finds the header, repairs numbers, and lists doubts |

`opening` and `scan` run in the locked process. They use `page_text.py`, `ruled_tables.py` and a few helpers from `layout`; the rest of `layout` runs in the server.

What passes between the steps is in `page_content.py`: a `PageContent` has the words and lines of a page, and a `Grid` is a table before its header is known.

To find where to change something on scans:

| Problem | File in `scan` |
|---|---|
| Letters are misread, or a page is turned the wrong way | `text_recognizer.py` |
| A long receipt is cut in a bad place | `long_page.py` |
| Speckle hides text or lines | `speckle.py` |
| Text from the back of the page appears, or pale text is missing | `show_through.py` |
| Rows of a tilted page mix | `page_leveler.py`, and `strong_tilt.py` from 3.5 degrees |
| Rows of a curled page mix | `page_curl.py` |
| The lines of a table are missed, or letters are taken for lines | `line_detection.py` |
| Broken or missing lines cut a table | `line_repair.py` |
| A box of lines is wrongly used, or left out, as a table | `tables_from_lines.py` |
