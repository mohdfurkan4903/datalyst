# Install without Docker

You install Postgres, then run three programs: the API, the worker and the web app.

You need Python 3.12 or later, [uv](https://docs.astral.sh/uv/), git, and Postgres 15 or later with the `vector` (pgvector) and `pg_trgm` extensions.

- [On a Linux server](#on-a-linux-server), with services that start by themselves
- [On a Mac, to try it](#on-a-mac-to-try-it)

## On a Linux server

These steps are for Ubuntu 24.04. On other systems, the package names differ.

### 1. Install the packages

```bash
sudo apt update && sudo apt install -y git curl postgresql postgresql-16-pgvector
```

```bash
curl -LsSf https://astral.sh/uv/install.sh | sudo env UV_INSTALL_DIR=/usr/local/bin sh
```

### 2. Create the database

Make a password with `openssl rand -hex 32` and use it in place of `PASSWORD`, here and in step 4:

```bash
sudo -u postgres psql -c "CREATE USER datalyst PASSWORD 'PASSWORD'" -c "CREATE DATABASE datalyst OWNER datalyst"
```

```bash
sudo -u postgres psql -d datalyst -c "CREATE EXTENSION vector" -c "CREATE EXTENSION pg_trgm"
```

### 3. Get Datalyst

```bash
sudo git clone https://github.com/mohdfurkan4903/datalyst.git /opt/datalyst
```

```bash
sudo useradd --system --home-dir /opt/datalyst --shell /usr/sbin/nologin datalyst && sudo chown -R datalyst:datalyst /opt/datalyst
```

```bash
cd /opt/datalyst && sudo -H -u datalyst uv sync --frozen --no-dev --all-extras
```

### 4. Settings

Create `/opt/datalyst/.env`. Make the secret key with `openssl rand -hex 32` and [keep a copy of it](deployment.md#secrets):

```dotenv
DATALYST_METASTORE_URL=postgresql://datalyst:PASSWORD@localhost:5432/datalyst
DATALYST_SECRET_KEY=YOUR-SECRET-KEY
DATALYST_UI_MCP_URL=https://YOUR-DOMAIN/mcp
```

The last line is the address people see under **Connect AI tools**. Any variable from [Settings](settings.md) can go in this file too. Let only Datalyst read it, then create the tables:

```bash
sudo chown datalyst:datalyst /opt/datalyst/.env && sudo chmod 600 /opt/datalyst/.env
```

```bash
cd /opt/datalyst && sudo -u datalyst .venv/bin/datalyst migrate
```

### 5. Start it

The three services start again after a crash or a reboot:

```bash
sudo cp /opt/datalyst/deploy/systemd/*.service /etc/systemd/system/ && sudo systemctl daemon-reload
```

```bash
sudo systemctl enable --now datalyst-api datalyst-worker datalyst-ui
```

Check that the API is ready:

```bash
curl http://127.0.0.1:8000/ready
```

### 6. Put a proxy in front

Datalyst now listens only on the server itself. Follow [Nginx](https.md#nginx) from step 2, or send your own proxy [these paths](https.md#any-other-proxy). To use Caddy, install it on the server and copy `deploy/Caddyfile`. In it, replace `{$SITE_ADDRESS}` with your domain, `api:8000` with `127.0.0.1:8000`, and `ui:8501` with `127.0.0.1:8501`.

Then open the site and create the admin account right away: the first visitor gets that page.

### Look after it

Logs:

```bash
sudo journalctl -u datalyst-api -u datalyst-worker -u datalyst-ui -f
```

After changing `.env`:

```bash
sudo systemctl restart datalyst-api datalyst-worker datalyst-ui
```

Upgrade (back up first):

```bash
cd /opt/datalyst && sudo -H -u datalyst git pull && sudo -H -u datalyst uv sync --frozen --no-dev --all-extras && sudo -u datalyst .venv/bin/datalyst migrate && sudo systemctl restart datalyst-api datalyst-worker datalyst-ui
```

Back up the database, and the uploaded files in `/opt/datalyst/data/files`:

```bash
sudo -u postgres pg_dump -Fc datalyst > datalyst-$(date +%F).dump
```

To restore, stop the services and put the backup into an emptied database. **This deletes what is in it now:**

```bash
sudo systemctl stop datalyst-api datalyst-worker datalyst-ui && sudo -u postgres dropdb datalyst && sudo -u postgres createdb -O datalyst datalyst && sudo -u postgres pg_restore -d datalyst < datalyst-2026-01-31.dump
```

Then put the files back, and update the tables and start again as for an upgrade.

If nobody can sign in, set a new password:

```bash
cd /opt/datalyst && sudo -u datalyst .venv/bin/datalyst reset-password EMAIL
```

## A natural voice for reading answers (optional)

Without it, browsers read answers with their own voice.

1. Download `pocket-tts` for your system from its [releases](https://github.com/kyutai-labs/pocket-tts/releases) and unpack it.
2. Start it. The first time, it downloads its model (about 220 MB). Keep it on this machine: it has no sign-in.

```bash
./pocket-tts serve --host 127.0.0.1 --port 8200
```

3. In Datalyst, enter `http://127.0.0.1:8200` under **Advanced → Reading aloud** and save. **Save and test** then plays a sentence.

## On a Mac, to try it

```bash
brew install uv postgresql@18 pgvector && brew services start postgresql@18
```

```bash
$(brew --prefix postgresql@18)/bin/createdb datalyst
```

```bash
git clone https://github.com/mohdfurkan4903/datalyst.git && cd datalyst
```

```bash
uv sync --frozen --no-dev --all-extras
```

Create `.env` in this folder. `YOUR-MAC-USER` is what `whoami` prints:

```dotenv
DATALYST_METASTORE_URL=postgresql://YOUR-MAC-USER@localhost:5432/datalyst
DATALYST_SECRET_KEY=YOUR-SECRET-KEY
```

```bash
.venv/bin/datalyst migrate
```

Run each of these in its own terminal, then open `http://localhost:8501`:

```bash
.venv/bin/datalyst api
```

```bash
.venv/bin/datalyst worker
```

```bash
.venv/bin/streamlit run ui/app.py
```
