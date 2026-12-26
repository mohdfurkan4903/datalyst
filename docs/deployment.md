# Deployment

How to run Datalyst for a team with Docker Compose. For a quick local try, the [README](../README.md#install) is enough. To install it without Docker, see [Install without Docker](install-without-docker.md).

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

### 2. Set up the domain and HTTPS

Point the domain at the server and open ports 80 and 443. The included Caddy then gets and renews the certificate itself.

[Domain, HTTPS and proxy](https.md) has the details, and the steps for **Nginx**, your own certificate or another proxy.

### 3. Start

```bash
docker compose -f deploy/compose.yaml up -d
```

Create the admin account right away, before you share the address: the first visitor gets that page. Then set the AI model and [connect your databases](databases.md).

### 4. Or set it up from a script

Everything in the web app can also be done through the API. This creates the admin account, chooses the model, adds a database and asks a question. It uses `curl` and `jq`:

```bash
SITE=https://datalyst.example.com
TOKEN=$(curl -sf $SITE/api/auth/setup --json '{"email": "you@example.com", "password": "A-LONG-PASSWORD"}' | jq -r .access_token)
AUTH="Authorization: Bearer $TOKEN"
curl -sf -X PUT $SITE/api/settings -H "$AUTH" --json '{"values": {"llm.provider": "openai", "llm.model": "gpt-4.1-mini", "llm.api_key": "YOUR-KEY"}}' > /dev/null
curl -sf $SITE/api/settings/test -H "$AUTH" --json '{"target": "llm"}'
SOURCE=$(curl -sf $SITE/api/sources -H "$AUTH" --json '{"name": "Sales", "url": "postgresql://datalyst_ro:PASSWORD@db.example.com:5432/sales"}' | jq -r .id)
curl -sf $SITE/api/sources/$SOURCE/status -H "$AUTH"
curl -sf $SITE/api/sources/$SOURCE/ask -H "$AUTH" --json '{"question": "How many orders did we get last month?"}'
```

`/api/auth/setup` works only once. After that, get a token from `/api/auth/login` with the same two fields. [API and commands](api.md) lists every request.

## Settings

Admins change almost everything in the web app, under **Settings**. The same options can be fixed in `deploy/.env`. **[Settings](settings.md) lists every one**, with its default and what it does.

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

### The voice that reads answers aloud

The `voice` service reads answers with [Pocket TTS](https://github.com/kyutai-labs/pocket-tts). Docker starts it for you. It gets only the text it reads, and has no access to the internet or your databases. The browser plays an answer while it is still being read. The voice works for one person at a time, so with many listeners some wait a moment. **Save and test** under **Advanced → Reading aloud** tells you if the server is too slow for that. It needs about 650 MB of memory and no graphics card. On x86 the processor needs AVX2 (Intel Haswell, AMD Zen, or newer).

To go without it, set `VOICE_REPLICAS=0` in `deploy/.env` and run `up -d` again. Browsers then read with their own voice.

## Secrets

`DATALYST_SECRET_KEY` encrypts the database passwords, certificates and SSH keys kept in the metastore. **Keep a copy apart from the backups:** without it, every connection has to be entered again.

- **Adding a key later:** set it, then run `up -d` again. Everything saved is then encrypted.
- **Changing it:** move the old value to `DATALYST_PREVIOUS_SECRET_KEYS`, set the new one, and run `up -d` again. After that, remove the old one.
- **Without Docker**, run `.venv/bin/datalyst migrate` before you restart the services. That is the step that encrypts.

AI model keys and the key that signs sign-ins are **not** encrypted. Protect the metastore and its backups like passwords.

## People

Admins manage everything, but can't open other people's chats. They can see the questions people asked, under **Activity**. Users ask questions, upload private files and see their own history. Each data source is open to all users, or only to the [groups](using.md#groups) and people an admin picks.

**Activity → Changes** shows who signed in and who changed people, groups, access, sources, settings and access tokens. It names settings, not their values. It is kept for good, with the email of whoever made the change, also after that person is removed. Wrong passwords are in the API's log.

If nobody can sign in, set a new password:

```bash
docker compose -f deploy/compose.yaml exec api datalyst reset-password <email>
```

## Backups

The metastore holds everything except uploaded files, which are in the `files` volume. Back up both.

```bash
docker compose -f deploy/compose.yaml exec -T metastore pg_dump -U datalyst -Fc datalyst > datalyst-$(date +%F).dump
```

```bash
docker compose -f deploy/compose.yaml exec -T api tar -czf - -C /data/files . > files-$(date +%F).tar.gz
```

To restore, also a backup from before an upgrade, first stop what uses the metastore and empty it. **This deletes what is in it now:**

```bash
docker compose -f deploy/compose.yaml stop api worker
```

```bash
docker compose -f deploy/compose.yaml exec -T metastore dropdb -U datalyst --force datalyst && docker compose -f deploy/compose.yaml exec -T metastore createdb -U datalyst datalyst
```

Then put both backups in:

```bash
docker compose -f deploy/compose.yaml exec -T metastore pg_restore -U datalyst -d datalyst < datalyst-2026-01-31.dump
```

```bash
docker compose -f deploy/compose.yaml run --rm --no-deps -T --entrypoint tar api -xzf - -C /data/files < files-2026-01-31.tar.gz
```

Start again only now, with the files in their place. This also updates the tables of an older backup:

```bash
docker compose -f deploy/compose.yaml up -d
```

Use the same `DATALYST_SECRET_KEY` as when the backup was made.

## Upgrade

Back up first, then:

```bash
git pull && docker compose -f deploy/compose.yaml pull && docker compose -f deploy/compose.yaml up -d
```

If updating the tables fails, nothing is changed.

This installs the newest release. To choose when to move, name a version from the [releases page](https://github.com/mohdfurkan4903/datalyst/releases) in `deploy/.env`, and change it there to upgrade:

```dotenv
DATALYST_IMAGE=ghcr.io/mohdfurkan4903/datalyst:0.2.0
```

To run your own changes to the code, build the image yourself:

```bash
docker compose -f deploy/compose.yaml up -d --build
```

## Growing

- **More questions at once:** raise `API_WORKERS`.
- **More or larger databases:** raise `WORKER_REPLICAS`.
- **Several servers:** the API and every worker must share the folder for uploaded files (`files.dir`), for example over NFS.

### Your own Postgres

Any Postgres 15 or later with the `vector` and `pg_trgm` extensions can be the metastore. Set its address in `deploy/.env`:

```dotenv
DATALYST_METASTORE_URL=postgresql://datalyst:<password>@your-host:5432/datalyst?sslmode=require
```

Then remove the `metastore` service, and the `depends_on` of `migrate`, from `deploy/compose.yaml`. If your Postgres doesn't let the `datalyst` user create extensions, have an administrator run `CREATE EXTENSION vector; CREATE EXTENSION pg_trgm;` in that database first.

## Monitoring

| Check | Where |
|---|---|
| The API runs | `GET /health` |
| The API can answer | `GET /ready` (503 when it can't) |
| Services | `docker compose -f deploy/compose.yaml ps` |
| Logs | `docker compose -f deploy/compose.yaml logs -f api worker` |
| Errors and traces | **Activity** in the web app |

When something fails on the server, the message shows a reference. Search the API's logs for it to find the details: every line about that request ends with `id=` and the reference.

## Before you open it to the internet

- [ ] It runs on HTTPS with a real domain, and only the proxy's ports are open.
- [ ] The admin account exists.
- [ ] `DATALYST_SECRET_KEY` is set, and a copy is kept elsewhere.
- [ ] Every database uses a read-only login.
- [ ] Sensitive data sources are limited to the people who need them, and each has the right [policy for the AI model](using.md#what-the-ai-model-sees).
- [ ] Backups run, and you have tried restoring one.
- [ ] Your firewall or proxy limits requests to `/api/auth/*` and `/oauth/*`. Datalyst locks an account for 15 minutes for an address that sent 10 wrong passwords, and for everyone after 50, but doesn't limit how many requests an address sends.

## Troubleshooting

| Problem | What to do |
|---|---|
| `migrate` says "password authentication failed" | The metastore was created with another `METASTORE_PASSWORD`. Use the old one. |
| **Data** says no worker is running | Start it: `docker compose -f deploy/compose.yaml up -d worker` |
| A data source shows an error | Open it to read the reason. Check the network and the login. |
| "No API key" when asking | Add the key under **AI model**. |
| An option is greyed out | It is set by a `DATALYST__...` variable. |
| The AI model still sees values of a source set to `names` | The policy only limits how tables are described. See [what the AI model sees](using.md#what-the-ai-model-sees). |
| A new column isn't found | Datalyst checks for changes every 5 minutes. **Check for changes** on the data source does it now. |
| The microphone doesn't start | It needs HTTPS, and permission in the browser. Your own proxy must allow `microphone=(self)` if it sends a `Permissions-Policy` header. |
| People are signed out | Sign-ins last 8 hours. Change it under **Advanced → Sign-in**. |
