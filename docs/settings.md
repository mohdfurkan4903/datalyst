# Settings

There are two kinds:

- **Startup variables** say how to start. They are only set in the environment.
- **Options** are everything else: the AI model, limits, memory, voice and so on. Admins change them in the web app under **Settings**, and changes apply within a few seconds.

## Where to write them

| Installed with | File | After a change |
|---|---|---|
| Docker | `deploy/.env` | Run `docker compose -f deploy/compose.yaml up -d` again |
| [Without Docker](install-without-docker.md) | `.env` in Datalyst's folder | Restart the API, the worker and the web app |

Write one `NAME=value` per line. Any option can be set there too. It then wins over the web app and is locked there:

```dotenv
DATALYST__LLM__PROVIDER=anthropic
DATALYST__LLM__MODEL=claude-sonnet-5-6
DATALYST__LLM__API_KEY=your-key
DATALYST__QUERY__MAX_ROWS=5000
```

The names have two underscores between the parts. Write yes and no as `true` and `false`.

A value of the wrong kind, such as a word for a number, stops Datalyst from starting, and the log says which one. Two mistakes are not caught: a misspelt variable name is ignored, and a provider or model that doesn't exist only fails when it is used. The web app refuses an unknown provider and a missing model when you save, but it can't tell whether a model's name is right. Check with [`datalyst config list`](api.md#commands), and **Save and test** under **AI model**.

## Startup variables

| Variable | Default | What it does |
|---|---|---|
| `DATALYST_SECRET_KEY` | – | Encrypts saved database passwords, certificates and SSH keys. At least 16 characters. See [Secrets](deployment.md#secrets) |
| `DATALYST_PREVIOUS_SECRET_KEYS` | – | Old secret keys, separated by commas, while you change the key |
| `DATALYST_METASTORE_URL` | With Docker, the included Postgres | Address of the Postgres database where Datalyst keeps its own data |
| `DATALYST_METASTORE_POOL_MIN_SIZE` | `1` | Connections to it that stay open, per process |
| `DATALYST_METASTORE_POOL_MAX_SIZE` | `10` | Most connections to it, per process |
| `DATALYST_SQLITE_DIR` | – | Folder of [SQLite files](databases.md#sqlite-on-the-server) that admins may connect |
| `DATALYST_UI_API_URL` | `http://localhost:8000` | Where the web app finds the API. Docker sets it |
| `DATALYST_UI_MCP_URL` | The site's address | The full address shown under **Connect AI tools**, such as `https://datalyst.example.com/mcp`. Needed on a server [without Docker](install-without-docker.md) |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | – | Also sends [traces](architecture.md#traces-and-logs) to an OpenTelemetry collector. The other standard `OTEL_EXPORTER_OTLP_...` variables work too, but not `..._PROTOCOL`: it is always HTTP. `OTEL_SERVICE_NAME` has no effect |
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY` | – | Used for that provider when no key is set as an option |
| `DATALYST_ACCESS_TOKEN` | – | Only for `datalyst mcp`: the [access token](ai-tools.md#as-a-local-command) of the person it acts for |

The included [services](install-without-docker.md#5-start-it) pass `.env` to the web app. If you start the web app by hand, set the two `DATALYST_UI_...` variables in its environment instead.

Only with Docker:

| Variable | Default | What it does |
|---|---|---|
| `METASTORE_PASSWORD` | – (required) | Password of the included Postgres. Can't be changed here after the first start |
| `SITE_ADDRESS` | `:80` | Your domain, for [automatic HTTPS](https.md#caddy-included) |
| `HTTP_PORT`, `HTTPS_PORT` | `80`, `443` | Ports of the included Caddy |
| `API_PORT`, `UI_PORT` | `8000`, `8501` | Ports on this machine when you use [your own proxy](https.md#nginx) |
| `API_WORKERS` | `2` | API processes. More answer more questions at once |
| `WORKER_REPLICAS` | `1` | Background workers. More read large databases faster |
| `VOICE_REPLICAS` | `1` | The natural voice that reads answers aloud. `0` saves its 650 MB of memory: browsers then read with their own voice |
| `DATALYST_IMAGE` | `ghcr.io/mohdfurkan4903/datalyst:latest` | The image to run. Name a version to [choose when to upgrade](deployment.md#upgrade) |

## Options

A dash means empty.

<!-- Made by `datalyst config options --markdown`. Don't edit below this line. -->

### Model that answers questions

| Variable | Default | What it does |
|---|---|---|
| `DATALYST__LLM__PROVIDER` | `openai` | LLM provider. One of: `openai`, `anthropic`, `google_genai`, `groq`, `ollama`, `lmstudio`, `vllm`. |
| `DATALYST__LLM__MODEL` | `gpt-4.1-mini` | Model name, for example gpt-4.1-mini or claude-sonnet-5-6. |
| `DATALYST__LLM__API_KEY` | – | API key for the provider. Not needed for local servers. |
| `DATALYST__LLM__BASE_URL` | – | Custom endpoint, for an OpenAI-compatible or local server. |
| `DATALYST__LLM__TEMPERATURE` | `0.0` | Sampling temperature; 0 gives the most consistent SQL. Allowed: 0 to 2. |
| `DATALYST__LLM__TIMEOUT_SECONDS` | `60` | Time limit for one model call. Allowed: more than 0. |
| `DATALYST__LLM__MAX_RETRIES` | `2` | Retries for a failed model call. Allowed: 0 to 10. |

### Background table and column descriptions

| Variable | Default | What it does |
|---|---|---|
| `DATALYST__DESCRIBE__ENABLED` | `true` | Write descriptions of tables and columns with the LLM. |
| `DATALYST__DESCRIBE__SAMPLE_ROWS` | `5` | Sample rows per table sent with a description request, for sources whose data policy allows rows. Allowed: 0 to 20. |
| `DATALYST__DESCRIBE__PROVIDER` | – | A separate, cheaper provider for descriptions. Empty uses the question model. One of: `openai`, `anthropic`, `google_genai`, `groq`, `ollama`, `lmstudio`, `vllm`. |
| `DATALYST__DESCRIBE__MODEL` | – | Model for descriptions. Empty uses the question model. |
| `DATALYST__DESCRIBE__API_KEY` | – | API key for the description provider. |
| `DATALYST__DESCRIBE__BASE_URL` | – | Custom endpoint for the description provider. |

### Meaning-based search

| Variable | Default | What it does |
|---|---|---|
| `DATALYST__EMBEDDINGS__PROVIDER` | – | Embedding provider. Empty turns meaning-based search off; keyword search still works. One of: `openai`, `google_genai`, `ollama`. |
| `DATALYST__EMBEDDINGS__MODEL` | – | Embedding model, for example text-embedding-3-small. |
| `DATALYST__EMBEDDINGS__API_KEY` | – | API key for embeddings. Empty reuses the LLM key when the provider is the same. |
| `DATALYST__EMBEDDINGS__BASE_URL` | – | Custom endpoint for embeddings. |
| `DATALYST__EMBEDDINGS__COLUMNS` | `true` | Embed every column as well as every table (better recall, more vectors). |

### Question answering

| Variable | Default | What it does |
|---|---|---|
| `DATALYST__AGENT__MAX_ATTEMPTS` | `3` | Attempts to write a working query before giving up. Allowed: 1 or more. |
| `DATALYST__AGENT__REWRITE_QUESTION` | `true` | Rewrite follow-up questions into stand-alone ones before searching. |

### Answers in plain English

| Variable | Default | What it does |
|---|---|---|
| `DATALYST__ANSWERS__IN_WORDS` | `true` | Also say in plain English what an answer shows. For this, the rows of the answer are sent to the AI model, unless the privacy choice of a source forbids it. Off, answers are shown as numbers, tables and charts only. |

### Choosing the tables a question needs

| Variable | Default | What it does |
|---|---|---|
| `DATALYST__RETRIEVAL__SEARCH_ABOVE_TABLES` | `30` | Search for relevant tables only when a source has more tables than this. Allowed: 0 or more. |
| `DATALYST__RETRIEVAL__TOP_K` | `10` | Tables sent to the model per question. Allowed: 1 or more. |
| `DATALYST__RETRIEVAL__MAX_TABLES` | `20` | Upper limit of tables after adding join paths. Allowed: 1 or more. |
| `DATALYST__RETRIEVAL__CANDIDATES` | `30` | Candidate tables considered by search. Allowed: 1 or more. |
| `DATALYST__RETRIEVAL__SELECT_ABOVE` | `12` | Let the model pick tables when there are more candidates than this. Allowed: 1 or more. |

### Running queries on data sources

| Variable | Default | What it does |
|---|---|---|
| `DATALYST__QUERY__TIMEOUT_SECONDS` | `30` | Statement timeout for queries on data sources. Allowed: more than 0. |
| `DATALYST__QUERY__MAX_ROWS` | `1000` | Most rows returned by one query. Allowed: more than 0. |
| `DATALYST__QUERY__POOL_MIN_SIZE` | `1` | Connections kept open per data source. PostgreSQL only. Allowed: 0 or more. |
| `DATALYST__QUERY__POOL_MAX_SIZE` | `5` | Most connections per data source and process. Allowed: 1 or more. |
| `DATALYST__QUERY__SAMPLE_VALUES` | `true` | PostgreSQL only: until a table is profiled, show the model example values from the database's own statistics. |

### Background worker

| Variable | Default | What it does |
|---|---|---|
| `DATALYST__SYNC__BATCH_SIZE` | `200` | Tables read from a data source in one batch. Allowed: 1 or more. |
| `DATALYST__SYNC__PROFILE_SAMPLE_ROWS` | `500` | Rows sampled to profile a table. Allowed: 10 or more. |
| `DATALYST__SYNC__PROFILE_MAX_AGE_HOURS` | `24` | Re-profile tables older than this. Allowed: more than 0, up to 87600. |
| `DATALYST__SYNC__POLL_INTERVAL_SECONDS` | `2.0` | How often an idle worker checks for jobs. Allowed: more than 0. |
| `DATALYST__SYNC__LEASE_SECONDS` | `300` | A job held longer than this by a stopped worker is retried. Allowed: 60 to 86400. |

### Chat and long-term memory

| Variable | Default | What it does |
|---|---|---|
| `DATALYST__MEMORY__ENABLED` | `true` | Remember earlier questions in a chat and what each user asked to be remembered. |
| `DATALYST__MEMORY__LEARN` | `true` | Let the assistant save definitions and preferences users state in a chat (for example "remember that revenue means paid orders"). |
| `DATALYST__MEMORY__TURNS` | `6` | Earlier questions of a chat the assistant sees when answering a follow-up. Instructions on how to answer are always kept. Allowed: 0 to 20. |
| `DATALYST__MEMORY__MAX_ITEMS` | `50` | Most long-term memories kept per user. Allowed: 1 to 500. |

### Asking by voice

| Variable | Default | What it does |
|---|---|---|
| `DATALYST__VOICE__ENABLED` | `true` | Let people speak their questions. Needs a provider that turns speech into text; recordings are sent to it and not kept by Datalyst. |
| `DATALYST__VOICE__PROVIDER` | – | Speech-to-text provider. Empty uses the question model's provider when it is openai or groq. 'local' is any OpenAI-compatible server at the base URL. One of: `openai`, `groq`, `local`. |
| `DATALYST__VOICE__MODEL` | – | Speech-to-text model. Empty uses gpt-transcribe on OpenAI and whisper-large-v3-turbo on Groq. |
| `DATALYST__VOICE__API_KEY` | – | API key for speech-to-text. Empty reuses the LLM key when the provider is the same. |
| `DATALYST__VOICE__BASE_URL` | – | Custom endpoint for speech-to-text. |
| `DATALYST__VOICE__LANGUAGE` | – | Two-letter code of the language people speak, such as en or hi. Empty detects it. |

### Reading answers aloud

| Variable | Default | What it does |
|---|---|---|
| `DATALYST__READING__ENABLED` | `true` | Read answers aloud with a natural voice that runs beside Datalyst, so the text stays on your server. Off, or when it can't be reached, the browser's own voice reads them. |
| `DATALYST__READING__URL` | – | Address of the natural voice, a Pocket TTS server. Docker sets it. Empty uses the browser's own voice. |
| `DATALYST__READING__SPEAKER` | `alba` | Whose voice reads the answers. One of: `alba`, `marius`, `javert`, `mary`, `michael`, `jane`. |

### Uploaded files

| Variable | Default | What it does |
|---|---|---|
| `DATALYST__FILES__DIR` | `data/files` | Folder where uploaded files and copies of Google Sheets and buckets are kept. The API and every worker must see the same folder. |
| `DATALYST__FILES__MAX_UPLOAD_MB` | `200` | Largest file that can be uploaded, or fetched from Google Sheets or a bucket. Allowed: 1 to 100000. |
| `DATALYST__FILES__USER_UPLOADS` | `true` | Let every user upload their own CSV, Excel, Parquet, PDF and SQLite files, and add Google Sheets. These are private to them and to admins. Off: only admins can add, change or replace them. What is there stays, and people can still use and delete theirs. |
| `DATALYST__FILES__MAX_USER_SOURCES` | `10` | Most sources from files and Google Sheets one user can have. Admins are not limited. Allowed: 1 or more. |
| `DATALYST__FILES__READ_SCANS` | `false` | Send pictures of scanned PDF pages to the AI model that answers questions, so that it reads the tables on them. Off: Datalyst reads them itself, and no page leaves the server. The model must accept pictures. |

### Sign-in

| Variable | Default | What it does |
|---|---|---|
| `DATALYST__AUTH__TOKEN_MINUTES` | `480` | How long a sign-in lasts. Allowed: 5 to 525600. |

### Tracing and logs

| Variable | Default | What it does |
|---|---|---|
| `DATALYST__TRACING__ENABLED` | `true` | Record a trace of every question, query and background job (each step, AI call and database query with its timing), with the log lines written meanwhile. Users see their own traces; admins see all. Warnings and errors are kept for admins even when this is off. |
| `DATALYST__TRACING__RECORD_PROMPTS` | `true` | Keep the full messages sent to the AI model and its replies in traces. They can include the schema, sample values, the rows of answers and the chat so far; only the user who asked and admins can see them. |
| `DATALYST__TRACING__KEEP_DAYS` | `14` | Days that traces and log lines are kept. Allowed: 1 to 3650. |

### AI tools (MCP)

| Variable | Default | What it does |
|---|---|---|
| `DATALYST__MCP__ENABLED` | `true` | Let AI tools (Claude, Cursor, VS Code and others) ask questions over MCP as the user who connected them, under that user's access rules. |
| `DATALYST__MCP__MAX_ROWS` | `200` | Most result rows sent back to an AI tool per call, to keep answers within its context window. Allowed: 1 to 10000. |
| `DATALYST__MCP__TOKEN_MAX_DAYS` | `365` | Longest lifetime a user can give a new access token. An app connected by signing in must also be connected again after this many days. Allowed: 1 to 3650. |
| `DATALYST__MCP__OAUTH_ENABLED` | `true` | Let AI tools connect by sending the user to Datalyst to sign in and approve them (OAuth), as ChatGPT requires. Turning it off disconnects those apps; access tokens keep working. |
| `DATALYST__MCP__PUBLIC_URL` | – | The site's address as AI tools see it, such as https://datalyst.example.com. Needed only when a proxy hides it; otherwise it is read from each request. |
