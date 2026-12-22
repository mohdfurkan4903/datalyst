# Deployment

How to run Datalyst for a team. For a quick local try, the [README](../README.md#install) is enough.

You need a server with Docker and Compose v2. Start with 2 CPU cores and 4 GB of memory. The server must be able to reach your databases and your AI model.

## What runs

| Service | Does |
|---|---|
| `proxy` | Caddy: HTTPS, and sends requests to the API or the web app |
| `ui` | The web app |
| `api` | The API, used by the web app and AI tools |
| `worker` | Reads and describes your databases in the background |
| `metastore` | Postgres, where Datalyst keeps everything it knows |
| `migrate` | Creates or updates the metastore's tables at each start, then stops |

## Set it up

### 1. Fill in `deploy/.env`

```bash
cp deploy/.env.example deploy/.env && chmod 600 deploy/.env
```

| Variable | Set it to |
|---|---|
| `METASTORE_PASSWORD` | A long random value: `openssl rand -hex 32` |
| `DATALYST_SECRET_KEY` | Another one (see [Secrets](#secrets)) |
| `SITE_ADDRESS` | Your domain, such as `datalyst.example.com` |

### 2. Set up HTTPS

Point the domain at the server and open ports 80 and 443. Caddy then gets and renews the certificate itself.

For an internal address, mount your own certificate into the proxy and add `tls /path/cert.pem /path/key.pem` to `deploy/Caddyfile`.

### 3. Start

```bash
docker compose -f deploy/compose.yaml up -d --build
```

Create the admin account right away, before you share the address: the first visitor gets that page. Then set the AI model and [connect your databases](databases.md).

## Settings

Admins change almost everything in the web app, under **Settings**. Changes apply within a few seconds, without a restart.

To fix an option from outside, add `DATALYST__<SECTION>__<KEY>` to `deploy/.env`, for example `DATALYST__LLM__MODEL=gpt-4.1-mini`. It then wins over the web app and is locked there.

List every option with its variable and description:

```bash
docker compose -f deploy/compose.yaml exec api datalyst config options
```

Show the values in use and where each comes from (secrets stay hidden):

```bash
docker compose -f deploy/compose.yaml exec api datalyst config list --include-sources
```

### AI models

| Provider | Value | Key |
|---|---|---|
| OpenAI, or any compatible server | `openai` (plus a server address) | Needed for OpenAI |
| Anthropic | `anthropic` | Needed |
| Google Gemini | `google_genai` | Needed |
| Groq | `groq` | Needed |
| Ollama | `ollama` | – |
| LM Studio | `lmstudio` | – |
| vLLM | `vllm` | – |

From inside Docker, `localhost` is the container itself. For a model server on the same machine, use its address on the network, or `http://host.docker.internal:<port>` on Docker Desktop.

A cheaper model can write the table descriptions (**Advanced → Table descriptions**), and an embedding model turns on search by meaning (**AI model → Search by meaning**).

For speech to text on your own server, set the provider under **Advanced → Voice** to `local` and enter its address, ending in `/v1`.

## Secrets

`DATALYST_SECRET_KEY` encrypts the database passwords, certificates and SSH keys kept in the metastore. **Keep a copy apart from the backups:** without it, every connection has to be entered again.

- **Adding a key later:** set it and restart. Everything saved is then encrypted.
- **Changing it:** move the old value to `DATALYST_PREVIOUS_SECRET_KEYS`, set the new one, and restart. After that, remove the old one.

AI model keys and the key that signs sign-ins are **not** encrypted. Protect the metastore and its backups like passwords.

## People

Admins manage everything. Users ask questions, upload private files and see their own history. Each data source is open to all users or only to those an admin picks.

If nobody can sign in, set a new password:

```bash
docker compose -f deploy/compose.yaml exec api datalyst reset-password <email>
```

## Backups

The metastore holds everything except uploaded files, which are in the `files` volume. Back up both.

```bash
docker compose -f deploy/compose.yaml exec -T metastore pg_dump -U datalyst -Fc datalyst > datalyst-$(date +%F).dump
```

Restore:

```bash
docker compose -f deploy/compose.yaml exec -T metastore pg_restore -U datalyst -d datalyst --clean --if-exists < datalyst-2026-01-31.dump
```

## Upgrade

Back up first, then:

```bash
git pull && docker compose -f deploy/compose.yaml up -d --build
```

If updating the tables fails, nothing is changed.

## Growing

- **More questions at once:** raise `API_WORKERS`.
- **More or larger databases:** raise `WORKER_REPLICAS`.
- **Several servers:** the API and every worker must share the folder for uploaded files (`files.dir`), for example over NFS.

### Your own Postgres

Any Postgres 15 or later with the `vector` and `pg_trgm` extensions can be the metastore. Set its address in `deploy/.env`:

```dotenv
DATALYST_METASTORE_URL=postgresql://datalyst:<password>@your-host:5432/datalyst?sslmode=require
```

Then remove the `metastore` service, and the `depends_on` of `migrate`, from `deploy/compose.yaml`.

## Monitoring

| Check | Where |
|---|---|
| The API runs | `GET /health` |
| The API can answer | `GET /ready` (503 when it can't) |
| Services | `docker compose -f deploy/compose.yaml ps` |
| Logs | `docker compose -f deploy/compose.yaml logs -f api worker` |
| Errors and traces | **Activity** in the web app |

Error messages show a reference. Search the API's logs for it to find the details.

## Before you open it to the internet

- [ ] It runs on HTTPS with a real domain, and only the proxy's ports are open.
- [ ] The admin account exists.
- [ ] `DATALYST_SECRET_KEY` is set, and a copy is kept elsewhere.
- [ ] Every database uses a read-only login.
- [ ] Sensitive data sources are limited to the people who need them, and each has the right [policy for the AI model](using.md#what-the-ai-model-sees).
- [ ] Backups run, and you have tried restoring one.
- [ ] Your firewall or proxy limits requests to `/api/auth/*` and `/oauth/*`. Datalyst locks an account for 15 minutes after 10 wrong passwords, but doesn't limit requests by address.

## Without Docker

Install Python 3.12 or later and [uv](https://docs.astral.sh/uv/), then:

```bash
uv sync --frozen --no-dev --all-extras
```

Set `DATALYST_METASTORE_URL` and `DATALYST_SECRET_KEY` in the environment or in `.env`. Create the tables:

```bash
uv run datalyst migrate
```

Run these three under your service manager:

```bash
uv run datalyst api --host 127.0.0.1 --port 8000 --workers 2
```

```bash
uv run datalyst worker
```

```bash
DATALYST_UI_API_URL=http://127.0.0.1:8000 uv run streamlit run ui/app.py --server.port 8501 --server.headless true
```

Put an HTTPS proxy with WebSocket support in front, with [these paths](ai-tools.md#with-your-own-proxy).

## Troubleshooting

| Problem | What to do |
|---|---|
| `migrate` says "password authentication failed" | The metastore was created with another `METASTORE_PASSWORD`. Use the old one. |
| **Data** says no worker is running | Start it: `docker compose -f deploy/compose.yaml up -d worker` |
| A data source shows an error | Open it to read the reason. Check the network and the login. |
| "No API key" when asking | Add the key under **AI model**. |
| An option is greyed out | It is set by a `DATALYST__...` variable. |
| A new column isn't found | Datalyst checks for changes every 5 minutes. **Check for changes** on the data source does it now. |
| The microphone doesn't start | It needs HTTPS, and permission in the browser. Your own proxy must allow `microphone=(self)` if it sends a `Permissions-Policy` header. |
| People are signed out | Sign-ins last 8 hours. Change it under **Advanced → Sign-in**. |
