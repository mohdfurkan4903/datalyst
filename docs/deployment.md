# Deploying Datalyst

This guide runs Datalyst for an organization: a web UI and API behind HTTPS, a background worker that keeps every database's catalog current, and a Postgres metastore.

## What runs

```
                        ┌─────────────── proxy (Caddy, HTTPS) ───────────────┐
 browser ──── 443 ────► │  /api/*, /mcp, /health, /ready → api  else → ui    │
                        └─────────────┬─────────────────────────┬────────────┘
                                      │                         │
                               ┌──────▼──────┐           ┌──────▼──────┐
                               │ api (8000)  │◄──────────┤  ui (8501)  │
                               │ FastAPI     │   HTTP    │  Streamlit  │
                               └──┬───────┬──┘           └─────────────┘
                   catalog, users │       │ read-only SQL
                   history, jobs  │       │
                         ┌────────▼──┐  ┌─▼────────────────────┐
                         │ metastore │  │ your databases       │
                         │ Postgres  │  │ (read-only accounts) │
                         │ +pgvector │  └─▲────────────────────┘
                         └────────▲──┘    │ fingerprints, profiles, samples
                                  │       │
                               ┌──┴───────┴──┐
                               │   worker    │  sync, profile, infer joins,
                               └─────────────┘  describe, embed
```

| Service | Purpose | Scale |
|---|---|---|
| `migrate` | Applies metastore migrations, then exits | runs once per start |
| `api` | REST API used by the UI and other clients | `API_WORKERS` processes per container; more containers behind the proxy |
| `worker` | Background sync and enrichment jobs | `WORKER_REPLICAS`; workers share the job queue safely |
| `ui` | Web interface | one or more containers |
| `metastore` | Postgres 16 with pgvector and pg_trgm | one; or use a managed Postgres |
| `proxy` | Caddy: HTTPS, routing, security headers | one |

All application services use the same image, built from the repository's `Dockerfile`.

## Requirements

- Docker with Compose v2.
- 2 CPU cores and 4 GB RAM for a small team; the worker and API scale out horizontally.
- An LLM: an API key for OpenAI, Anthropic, Google Gemini or Groq, or a local server (Ollama, LM Studio, vLLM) reachable from the containers. You enter it in the web UI after installing.
- Network access from the Datalyst host to each database you connect.

## Install

From the repository root:

```bash
cp deploy/.env.example deploy/.env
```

`deploy/.env` holds only what is needed to start. Set `METASTORE_PASSWORD` to any long random value.

Start everything:

```bash
docker compose -f deploy/compose.yaml up -d --build
```

Open `http://localhost` (or the `HTTP_PORT` you set):

1. **Create the admin account.** On a new installation the first page asks for it; it disappears once any user exists. Do this right after starting, before the address is shared.
2. **Settings → AI model:** choose the provider and model, add the API key and click **Save and test**. Optionally set a cheaper model for background descriptions and an embedding model.
3. **Settings → Data:** add each database with a read-only login (below). Within a minute or two the worker syncs, profiles and links its tables; AI descriptions follow.
4. **Settings → People:** add your team. Each data source is open to all users unless you limit it to picked users under **Settings → Data → Manage → Who can use it**.

## Configuration

Only one value comes from the environment: `DATALYST_METASTORE_URL` (set by the compose file). Every other option is kept in the metastore and edited by admins on the **Settings** page. Changes reach all API and worker containers within a few seconds, without a restart. API keys are never displayed again after saving.

To manage an option in code or a secret manager instead, add `DATALYST__<SECTION>__<KEY>` to `deploy/.env` (it is passed to every Datalyst container), for example `DATALYST__LLM__API_KEY=...`. An environment variable wins over the stored value and locks the option in the UI. Precedence: environment variable, then Settings page, then default.

To see the effective configuration, use **Settings → Advanced → Download config**, or:

```bash
docker compose -f deploy/compose.yaml exec api datalyst config list --include-sources
```

`datalyst config options` lists every option with its environment variable. Secrets are always shown as `< hidden >`.

## Production setup

### 1. Domain and HTTPS

Point a DNS record (for example `datalyst.example.com`) at the server, then set in `deploy/.env`:

```dotenv
SITE_ADDRESS=datalyst.example.com
HTTP_PORT=80
HTTPS_PORT=443
```

Caddy obtains and renews a Let's Encrypt certificate automatically (ports 80 and 443 must be reachable from the internet). For an internal-only host, use an address like `datalyst.corp.internal` with your own certificate: mount it into the proxy container and add a `tls /path/cert.pem /path/key.pem` line to `deploy/Caddyfile`.

### 2. Secrets

**Encrypt database credentials.** Set `DATALYST_SECRET_KEY` in `deploy/.env` to a long random value before adding databases:

```bash
openssl rand -base64 32
```

Every database connection (address with its password, TLS certificates and keys, SSH keys and passwords) is then encrypted in the metastore with it (Fernet: AES-128 and HMAC-SHA256). Keep a copy of the key somewhere safe, apart from the metastore backups: without it the stored connections can't be read, and each would have to be entered again.

- **Already running without a key?** Set it and restart: `migrate` encrypts every stored connection, and prints how many.
- **Changing the key:** set the new value as `DATALYST_SECRET_KEY`, move the old one to `DATALYST_PREVIOUS_SECRET_KEYS` (several can be listed, separated by commas), and restart. `migrate` re-encrypts everything with the new key; once it has, remove the old one.
- Every API and worker process needs the same key (the compose file passes `deploy/.env` to all of them).
- Without a key, connections are stored as plain text, and `migrate` prints a warning.

Not yet encrypted: LLM API keys (Settings page) and the random key that signs sign-ins. So in any case:

- Treat the metastore and its backups as credential stores: restrict network access to it, use a strong `METASTORE_PASSWORD`, and encrypt backups at rest.
- Give Datalyst its own read-only database logins and its own LLM keys, so they can be rotated or revoked without affecting anything else.
- Keep `deploy/.env` (ignored by git) readable only by the deploying user: `chmod 600 deploy/.env`.

Connection URLs and API keys are never returned by the API or shown in the UI after saving.

### 3. Start

```bash
docker compose -f deploy/compose.yaml up -d --build
```

`migrate` applies migrations; `api`, `worker` and `ui` start after it succeeds. Check the state:

```bash
docker compose -f deploy/compose.yaml ps
```

### 4. Connect databases safely

Create a dedicated read-only login in each database you connect. Datalyst also blocks writes itself (query validation and read-only sessions), but a read-only account is the strongest guarantee:

```sql
CREATE ROLE datalyst_ro LOGIN PASSWORD '<long random password>';
GRANT CONNECT ON DATABASE sales TO datalyst_ro;
GRANT USAGE ON SCHEMA public TO datalyst_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO datalyst_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO datalyst_ro;
ALTER ROLE datalyst_ro SET default_transaction_read_only = on;
ALTER ROLE datalyst_ro SET statement_timeout = '60s';
```

Grant `SELECT` only on what people may query; tables the account cannot read are invisible to Datalyst. `pg_stats` statistics are used for profiling, so make sure `ANALYZE` runs (autovacuum does this by default).

For MySQL, the equivalent login (use `'%'` or the host Datalyst connects from):

```sql
CREATE USER 'datalyst_ro'@'%' IDENTIFIED BY '<long random password>';
GRANT SELECT ON sales.* TO 'datalyst_ro'@'%';
```

Connect with `mysql://datalyst_ro:<password>@host:3306/sales`. The database in the URL is the one questions are answered from; leave it out to read every database the login can see. Datalyst starts every MySQL session read-only with a query time limit. MySQL keeps no column statistics, so profiling uses a bounded sample of each table; run `ANALYZE TABLE` now and then so row counts are close.

For SQL Server, create a login on the server, then a user with the `db_datareader` role in the database:

```sql
USE master;
CREATE LOGIN datalyst_ro WITH PASSWORD = '<long random password>';
USE sales;
CREATE USER datalyst_ro FOR LOGIN datalyst_ro;
ALTER ROLE db_datareader ADD MEMBER datalyst_ro;
```

To expose only some tables, leave out the role and grant `SELECT` on a schema or table instead: `GRANT SELECT ON SCHEMA::reporting TO datalyst_ro;`. Connect with `sqlserver://datalyst_ro:<password>@host:1433/sales` (`mssql://` works too). SQL Server has no read-only session setting for ordinary databases, so Datalyst runs each query in a transaction that it always rolls back, on top of checking the query first; the read-only login matters most here. For a named instance, use `?instance=SQLEXPRESS` without a port: the port is asked of the SQL Server Browser service (UDP 1434), which an SSH tunnel can't carry, so give the port when using a tunnel. Windows (domain) logins are not supported yet: use a SQL Server login or, on Azure, Microsoft Entra ID.

For Oracle, create a user and let it read the schema's tables:

```sql
CREATE USER datalyst_ro IDENTIFIED BY "<long random password>";
GRANT CREATE SESSION TO datalyst_ro;
-- Oracle 23ai and later: everything in the schema, tables added later included.
GRANT SELECT ANY TABLE ON SCHEMA sales TO datalyst_ro;
```

Before 23ai, grant each table (`GRANT SELECT ON sales.orders TO datalyst_ro;`), or let the database write the statements:

```sql
SELECT 'GRANT SELECT ON sales."' || object_name || '" TO datalyst_ro;'
FROM all_objects WHERE owner = 'SALES' AND object_type IN ('TABLE', 'VIEW');
```

Connect with `oracle://datalyst_ro:<password>@host:1521/ORCLPDB1`, where the last part is the service name (`lsnrctl services` lists them); for a database reached by its SID, use `oracle://...@host:1521/?sid=ORCL`. In Oracle a schema is a user, so enter the owner of the tables under **Schemas**: without it Datalyst reads every schema the user can see, except Oracle's own. No Oracle Client is needed.

- Each query runs in a `READ ONLY` transaction, and calls to PL/SQL packages and functions in a schema (`utl_http.request`, `sales.my_function`) are refused, since such a function can write or reach other servers. Queries over database links are refused too.
- Row counts come from Oracle's statistics, which it gathers every night.
- **Autonomous Database** should work but has not been tested: allow connections without a wallet, or upload the wallet's certificates (`ewallet.pem` holds the client certificate and key; the key must have no passphrase) and use port 1522 with the `verify-full` mode.
- Not supported: Windows/Kerberos sign-in, cloud tokens (IAM), and Oracle's own network encryption (`SQLNET.ENCRYPTION_SERVER = REQUIRED`). Use TLS instead.

For ClickHouse, create a user who may only read the database:

```sql
CREATE USER datalyst_ro IDENTIFIED BY '<long random password>';
GRANT SELECT ON sales.* TO datalyst_ro;
```

Connect with `clickhouse://datalyst_ro:<password>@host:8123/sales`, or port 8443 for an encrypted connection (ClickHouse Cloud always uses 8443). This is the HTTP port, not the native one (9000 or 9440). The database in the URL is the one questions are answered from; leave it out to read every database the user can see, or name several under **Schemas**.

- Each query is sent with `readonly = 1`, so ClickHouse itself refuses changes. Reading files, web addresses and other servers from a query (`file()`, `url()`, `s3()`, `remote()`...) and `SETTINGS` in a query are refused too.
- Three settings make ClickHouse answer like other databases: `join_use_nulls` (a `LEFT JOIN` without a match gives `NULL`, not `0`), `final` (tables such as `ReplacingMergeTree` show only the newest version of each row) and `union_default_mode = 'DISTINCT'`. Don't give the user a `readonly` profile or `SETTINGS readonly = 1`: such a user can't change settings, so Datalyst can't set these three or a time limit on the server.
- `final` makes big tables with old row versions slower to read. Run `OPTIMIZE TABLE ... FINAL` or let ClickHouse merge them to keep it quick.
- ClickHouse has no foreign keys, and its primary key may repeat, so Datalyst finds out from the data which columns are unique and how tables join. For tables over 10 million rows it counts only the columns the table is sorted by, so add a verified query or an instruction if a join to such a table is missed.
- Tables that read a queue (Kafka, RabbitMQ, NATS, S3Queue) are left out: reading them would take messages off it.

For MongoDB, create a user with the built-in `read` role on the database:

```javascript
use sales
db.createUser({ user: "datalyst_ro", pwd: "<long random password>", roles: [{ role: "read", db: "sales" }] })
```

Connect with `mongodb://datalyst_ro:<password>@host:27017/sales`. If the user was created in another database, name it: `?authSource=admin`. For a replica set, list the servers (`host1:27017,host2:27017`) or add `?replicaSet=rs0`. Atlas addresses (`mongodb+srv://...`) work as Atlas shows them, with the database added after the host; let Datalyst's address into the project's IP access list.

- The assistant writes queries as in the MongoDB shell, such as `db.orders.aggregate([...])`; `find`, `countDocuments` and `distinct` work too. Datalyst reads them as plain values and never runs JavaScript.
- MongoDB has no fixed columns, so Datalyst reads the 200 oldest and 200 newest documents of each collection to learn its fields. A field inside an object is listed as `address.city`. A `$jsonSchema` validator, when there is one, adds its fields and descriptions.
- MongoDB answers a misspelled field, or a date compared with a text, with an empty result instead of an error. Datalyst checks for both before running a query and has the assistant correct it.
- To keep reports off the primary, add `?readPreference=secondaryPreferred`.

### SQLite files on the server

Anyone allowed to upload can upload a SQLite file. To ask about a live one, put it (or mount its folder) where the API and every worker can read it, and name that folder in the environment of both:

```yaml
# deploy/compose.override.yaml
services:
  api:
    environment:
      DATALYST_SQLITE_DIR: /data/sqlite
    volumes:
      - /srv/myapp/data:/data/sqlite:ro
  worker:
    environment:
      DATALYST_SQLITE_DIR: /data/sqlite
    volumes:
      - /srv/myapp/data:/data/sqlite:ro
```

Start with both files: `docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml up -d`. Then add the source as **SQLite file on the server** with its path in that folder, or as `sqlite:///shop.db`.

- An admin can add any SQLite file in that folder and nothing outside it, links included. The folder can be set only here, not on the Settings page. Without it, only uploads work.
- SQLite has no logins: file permissions decide what can be read. The container runs as user `datalyst`, which must be able to read the file. Mount the folder read-only (`:ro`), so Datalyst can't leave helper files there that your program can't write to.
- Questions see changes as soon as they are committed. A file in WAL mode can be read while it is being written; in the older mode a question waits up to 5 seconds for the writer.
- Keep the file on a local disk of the same machine. SQLite's locks don't work reliably over NFS or SMB, or between a Mac or Windows host and Docker Desktop.

### Encryption, SSH tunnels and cloud sign-in

Under **Settings → Data → Add data**, a database can be entered as separate fields or as one connection URL, with three optional parts. **Test connection** tries everything without saving.

**Encryption (TLS).** Pick a mode and, if needed, upload certificates (PEM files):

| Mode | Encrypted | Certificate checked | Use it when |
|---|---|---|---|
| Default | When the server offers it | No | Trusted private networks |
| `disable` | Never | – | The server has no TLS and the network is trusted |
| `require` | Always; fails without TLS | No | Encryption matters, but you have no CA certificate |
| `verify-ca` | Always | Signed by a trusted CA | The host name differs from the certificate's (an IP address, a tunnel) |
| `verify-full` | Always | Trusted CA and the right host name | Production. Safest |

- Without an uploaded CA certificate, the verify modes trust the operating system's CAs. Cloud databases are signed by their provider's own CA: download it (for example the [Amazon RDS bundle](https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem) or the Azure and Google Cloud SQL server CA) and upload it.
- A **client certificate and key** sign in to servers that require them (PostgreSQL `cert` authentication, MySQL `REQUIRE X509`).
- The same modes work for PostgreSQL, MySQL/MariaDB and SQL Server. In a URL, the drivers' own options still work: `?sslmode=verify-full` for PostgreSQL, `?ssl-mode=VERIFY_IDENTITY` (or `?ssl=true` for `require`) for MySQL.
- **SQL Server** always offers TLS, so the default mode encrypts too, without checking the certificate. The usual ODBC options work in the URL: `Encrypt=yes` checks the certificate and host name like `verify-full`, adding `TrustServerCertificate=yes` makes it `require`, and `HostNameInCertificate=<name>` checks for a different name. `Encrypt=strict` (TDS 8) is not supported. SQL Server has no client certificate sign-in.
- **Oracle** encrypts on a port of its own (TCPS, usually 2484), so nothing is encrypted by default and there is no `prefer`: set that port and `require` or a verify mode. In a URL, `?protocol=tcps` means `verify-full`.
- **ClickHouse** also encrypts on a port of its own (8443). On that port, or with `?secure=true`, the default mode works like `verify-full`; on any other port it does not encrypt. A user created with `IDENTIFIED WITH ssl_certificate CN '...'` signs in with a client certificate: upload it and leave the password empty.
- **MongoDB** encrypts when told to: `mongodb+srv://` addresses and `?tls=true` work like `verify-full`, others are not encrypted by default, and there is no `prefer`. With a client certificate and no password, the certificate is the sign-in (X.509): the user is its subject, created in the `$external` database.
- With `require` or a verify mode, Datalyst refuses a server that doesn't offer TLS instead of silently connecting unencrypted.

**SSH tunnel.** For a database only reachable through a bastion (jump) host: give the SSH host, port, user and either a private key (OpenSSH or PEM; Ed25519, ECDSA or RSA, with its passphrase if it has one) or a password. The database host and port are as the bastion sees them, for example the private address of an RDS instance. The SSH server must allow forwarding (`AllowTcpForwarding yes`, the OpenSSH default).

- The bastion is checked like `ssh` checks `known_hosts`. Paste its public key (a line from `known_hosts` or `/etc/ssh/ssh_host_ed25519_key.pub`) or leave it empty: the first test then shows the key's fingerprint (compare it with `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` on the bastion) and saves it with the source. From then on a different key is refused, since it could mean someone is intercepting the connection. If the bastion is rebuilt, tick **Forget it** and test again.
- TLS still works through a tunnel and still checks the database's real host name.
- The tunnel listens on 127.0.0.1 only, inside the Datalyst process, and reconnects when the SSH connection drops.

**Cloud sign-in (IAM).** Instead of a stored password, Datalyst asks the cloud for a short-lived token each time it connects, as the machine or container it runs on. TLS is always on for this.

| Choice | Databases | Credentials used | Database user setup |
|---|---|---|---|
| AWS IAM | RDS and Aurora PostgreSQL / MySQL | The instance or task role, or `AWS_*` environment variables (boto3's usual lookup). The region is read from the RDS host name, or entered. | PostgreSQL: `GRANT rds_iam TO datalyst_ro;` MySQL: `CREATE USER datalyst_ro IDENTIFIED WITH AWSAuthenticationPlugin AS 'RDS';` The role needs `rds-db:connect`. |
| Microsoft Entra ID | Azure Database for PostgreSQL / MySQL flexible server | The managed identity, or `AZURE_*` environment variables (`DefaultAzureCredential`) | Add the identity as a Microsoft Entra administrator or create a database role for it |
| Microsoft Entra ID | Azure SQL Database and Managed Instance | The same | `CREATE USER [<identity name>] FROM EXTERNAL PROVIDER;` then `ALTER ROLE db_datareader ADD MEMBER [<identity name>];` |
| Google Cloud IAM | Cloud SQL for PostgreSQL / MySQL | The service account (Application Default Credentials) | Add the service account as an IAM database user; it needs `roles/cloudsql.instanceUser` |
| AWS IAM | MongoDB Atlas | The same | Add the role as a database user of type AWS IAM in Atlas; no user name is needed in the connection |

SQL Server on Amazon RDS and Google Cloud SQL takes no IAM tokens, and neither do Oracle and ClickHouse: use a login and password there.

The user name in the connection is the database user above (for Google, the service account e-mail without `.gserviceaccount.com` for PostgreSQL). The Docker image includes the cloud libraries; installing from source, add the extra: `pip install "datalyst[aws]"` (or `azure`, `gcp`).

### AI tools

AI tools connect to `https://<your site>/mcp`, either with an access token or by sending the user to Datalyst to sign in (OAuth). Nothing needs setting up with the provided compose file; with your own proxy, send these paths to the API (port 8000) and everything else to the UI:

- `/mcp`
- `/oauth/*`
- `/.well-known/oauth-authorization-server`, `/.well-known/oauth-protected-resource` and `/.well-known/oauth-protected-resource/mcp`
- `/api/*`, `/health` and `/ready`

The proxy must pass the original `Host` header and set `X-Forwarded-Proto`. If it can't, set the site's address under **Settings → Advanced → AI tools** (`mcp.public_url`, or `DATALYST__MCP__PUBLIC_URL`).

ChatGPT, Claude's connectors and the Gemini app call Datalyst from their own servers, so for them the site must be reachable from the internet over `https` on port 443. If you'd rather not expose the web app, publish only `/mcp`, `/oauth/*` and the `/.well-known/` paths above. Tools that run on the user's computer (Codex, Claude Code, Cursor, VS Code) also work on a private network. To allow only access tokens, turn off `mcp.oauth_enabled`.

Before opening Datalyst to the internet:

- Serve it over `https` only, and keep it updated.
- Limit requests per client address on your proxy or firewall for `/oauth/*` and `/api/auth/*`. Datalyst locks an account after 10 wrong passwords and caps what strangers can store, but doesn't limit requests by address.
- Remember that answers go to the AI tool's provider, and that text stored in your data can try to steer the AI that reads it. Datalyst itself stays read-only and within the user's data sources whatever the tool is told, but the tool may be connected to other things.

### Voice

The microphone needs HTTPS (any browser refuses it on a plain `http://` address other than `localhost`), so set a domain first. If a proxy of your own sends a `Permissions-Policy` header, it must allow `microphone=(self)`. Recordings are at most 5 minutes (10 MB) and go through the API to the speech-to-text provider. For a server of your own, set `voice.provider` to `local`, `voice.base_url` to its address (ending in `/v1`) and `voice.model` to the model it serves, then press **Test connection**.

### Uploaded files

CSV, Excel and Parquet files uploaded in the UI are stored as Parquet in the folder set by `files.dir` (`/data/files` in the image, on the `files` volume). The API and every worker must see the same folder: with the provided compose file this works on one host; across hosts, mount shared storage (for example NFS or EFS) at the same path on each. Include the `files` volume in your backups. The size limit is `files.max_upload_mb` (200 MB by default, change it on the Settings page, under Advanced); the API streams an upload to disk and converts it with DuckDB, so memory stays modest but a large file takes longer to import. An uploaded SQLite database is kept there unchanged. Deleting the source deletes its files, and so does removing the user who uploaded a private one. Every user can upload by default; to turn that off or cap it, use `files.user_uploads` and `files.max_user_sources` (admins are not limited). Uploads go through the API, so put the usual limits for request size and rate on the proxy if users are untrusted.

When adding the source, choose what may be sent to the LLM to write descriptions:

| Policy | Sent to the LLM |
|---|---|
| `rows` | Names, types, statistics, common values and 5 sample rows per table (best descriptions) |
| `stats` | Everything above except rows |
| `names` | Table and column names, types and keys only |

Questions themselves always send the relevant tables' structure, descriptions and matching values to the LLM. Use a self-hosted model (Ollama, vLLM) if no data may leave your network.

### 5. People and access

- There are two roles. **Admins** manage data sources, users and settings. **Users** ask questions and see their own history; they cannot change anything shared.
- Admins add, block, unblock and remove users under **Users**. If nobody can sign in, run `docker compose -f deploy/compose.yaml exec api datalyst reset-password <email>`.
- Each data source is open to all users or only to users an admin picks (**Settings → Data → Manage → Who can use it**). Admins can always use every source.
- Blocking a user, or changing their password or role, ends their sessions immediately.
- Error messages in the UI and API never contain stack traces or internal details. Each error carries a reference matching the request's `x-request-id`, which finds the full details in the API logs.

## Using a managed Postgres as the metastore

Any Postgres 15+ with the `vector` and `pg_trgm` extensions works (Amazon RDS, Cloud SQL, Azure Database for PostgreSQL all provide both). Create a database and a user that owns it, have an administrator run `CREATE EXTENSION vector; CREATE EXTENSION pg_trgm;` if your provider requires it, then set in `deploy/.env`:

```dotenv
DATALYST_METASTORE_URL=postgresql://datalyst:<password>@your-host:5432/datalyst?sslmode=require
```

and remove the `metastore` service and the `migrate` service's `depends_on: metastore` from `deploy/compose.yaml` (or override them in a `compose.override.yaml`).

## Scaling

- **Questions per second:** raise `API_WORKERS` (processes per container) or run more `api` containers behind the proxy. Each process keeps an in-memory copy of each catalog and reloads it only when the catalog version changes, so the metastore load stays low.
- **Many or large databases:** raise `WORKER_REPLICAS`. Jobs are claimed with `FOR UPDATE SKIP LOCKED`, so workers never duplicate work; a worker that dies mid-job has its job picked up again after `DATALYST_WORKER_LEASE_SECONDS`.
- **Very large schemas:** retrieval sends the model only the relevant tables (`DATALYST_RETRIEVAL_*` settings), so prompt size does not grow with the number of tables.

## Upgrading

```bash
git pull
```

```bash
docker compose -f deploy/compose.yaml up -d --build
```

`migrate` applies any new migrations before the API and worker restart. (Before version 0.1.0 the migrations were consolidated into one; a metastore created by an earlier development build must be recreated.) Migrations run inside one transaction under an advisory lock, so a failed migration leaves the metastore unchanged and two starting stacks cannot apply the same migration twice. Back up first (below).

## Backups

Everything Datalyst knows (settings, connections and API keys, catalogs, descriptions written by people, glossary, examples, users, history) lives in the metastore, so one dump backs up everything. The dump contains LLM API keys in plain text (and database connections too, unless `DATALYST_SECRET_KEY` is set): store it encrypted, and keep the secret key apart from it.

```bash
docker compose -f deploy/compose.yaml exec -T metastore pg_dump -U datalyst -Fc datalyst > datalyst-$(date +%F).dump
```

Restore into an empty metastore:

```bash
docker compose -f deploy/compose.yaml exec -T metastore pg_restore -U datalyst -d datalyst --clean --if-exists < datalyst-2026-01-31.dump
```

## Monitoring

| Check | How |
|---|---|
| API liveness | `GET /health` |
| API readiness (metastore reachable, migrations applied) | `GET /ready` (503 when not ready) |
| UI | `GET /_stcore/health` on the ui container |
| Worker | **Settings → Data → Manage** warns when no worker is running |
| LLM spend | `GET /api/usage` (admins) |
| Logs | `docker compose -f deploy/compose.yaml logs -f api worker`; every API request is logged with status, duration and an `x-request-id` |

Containers have health checks; `docker compose ps` shows them.

## Security checklist

- [ ] HTTPS on a real domain (`SITE_ADDRESS`); plain HTTP only for local trials.
- [ ] Metastore reachable only from Datalyst's containers, and its backups encrypted; `deploy/.env` readable only by the deploying user.
- [ ] Every data source uses a read-only database account with `SELECT` only on what people may query.
- [ ] LLM data policy chosen per source; a self-hosted model if data must not leave the network.
- [ ] Admin account created right after the first start, before the address was shared.
- [ ] Sensitive data sources limited to the users who need them (**Settings → Data → Manage → Who can use it**).
- [ ] Metastore backups scheduled and a restore tested.
- [ ] The API and UI ports are not exposed directly; only the proxy is published.
- [ ] Rate limiting for sign-in and questions at your edge (a load balancer, WAF, or a Caddy build with a rate-limit module), if the service is reachable from outside your network.

## Running without Docker

Install with `uv sync --frozen --no-dev --all-extras`, export `DATALYST_METASTORE_URL` (or put it in `.env` in the working directory), and run each process under your service manager (systemd, supervisord):

```bash
datalyst migrate
```

```bash
datalyst api --host 0.0.0.0 --port 8000 --workers 2
```

```bash
datalyst worker
```

```bash
DATALYST_UI_API_URL=http://127.0.0.1:8000 streamlit run ui/app.py --server.port 8501 --server.headless true
```

Put a reverse proxy with HTTPS in front, routing `/api/*`, `/mcp`, `/health` and `/ready` to the API and everything else to the UI (WebSocket support is required for the UI).

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `migrate` exits with "password authentication failed" | The metastore volume was created earlier with a different `METASTORE_PASSWORD`. Use the original password, or remove the volume to start fresh (this deletes all Datalyst data). |
| Containers from the development `docker-compose.yml` get replaced | Both files share a project name. The deployment file uses `datalyst-deploy`; keep it distinct if you rename things. |
| **Settings → Data** says no worker is running | Start it: `docker compose -f deploy/compose.yaml up -d worker`, then check its logs. |
| A source shows `error` | The worker cannot reach or read the database; the message is shown on the page. Check the network path and the read-only account. |
| Descriptions or embeddings are slow | Free-tier LLM rate limits; jobs pause and resume automatically. Set a separate, cheaper model under **Settings → Advanced → Table descriptions**. |
| Questions fail with "No API key" | Add the key under **Settings → AI model** and click **Save and test**. |
| A setting is greyed out | It is pinned by a `DATALYST__...` environment variable on the containers; change or remove the variable. |
| Answers ignore a new column | The worker checks for schema changes every 5 minutes by default; click **Check for schema changes** to check now. Queries that hit a missing table or column re-sync automatically. |
| Signed out after a while | Sign-ins last 8 hours by default (**Settings → Advanced → Sign-in**). |
