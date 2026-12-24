# For AI agents

Datalyst answers questions about databases in plain English. This page tells you which guide holds what, so you can install, configure or change it.

## Installing or running it

| The user wants to | Follow |
|---|---|
| Try it on their computer with Docker | [README: Install](README.md#install) |
| Run it on a server with Docker | [Deployment](docs/deployment.md) |
| Run it without Docker | [Install without Docker](docs/install-without-docker.md) |
| Use a domain and HTTPS, with Caddy, Nginx or another proxy | [Domain, HTTPS and proxy](docs/https.md) |
| Set it up from a script, without the web app | [Deployment: from a script](docs/deployment.md#4-or-set-it-up-from-a-script) |
| Change a setting or environment variable | [Settings](docs/settings.md) lists all of them |
| Use the HTTP API or the `datalyst` command | [API and commands](docs/api.md) lists all of them |
| Correct descriptions, joins or business terms | [Teach it about your data](docs/api.md#teach-it-about-your-data) |
| Connect a database with a read-only login | [Connecting databases](docs/databases.md) |
| Connect ChatGPT, Claude, Cursor or another AI tool | [Connecting AI tools](docs/ai-tools.md) |
| Back up, upgrade or fix a problem | [Deployment](docs/deployment.md#troubleshooting) |

Before you start, ask the user for what only they have: the domain, the AI provider and its key, the database address and login, and the admin's email.

Take care with these:

- Generate `METASTORE_PASSWORD` and `DATALYST_SECRET_KEY` with `openssl rand -hex 32`. Tell the user to keep a copy of the secret key: saved connections can't be read without it.
- `METASTORE_PASSWORD` can't be changed in `deploy/.env` after the first start.
- Never commit `.env` or `deploy/.env`, or show their values.
- The first visitor creates the admin account. Do it before the address is public.
- `docker-compose.yml` in the main folder only starts test databases. The app is in `deploy/compose.yaml`.
- `docker compose down -v` deletes all of Datalyst's data. Never use `-v` on an installation in use.

To check that it works: `GET /ready` answers 200, and every service in `docker compose -f deploy/compose.yaml ps` is up.

## Changing the code

Read [Architecture](docs/architecture.md) first: the parts, how each behaves, and [where the code is](docs/architecture.md#where-the-code-is). [Contributing](CONTRIBUTING.md) has the setup and the tests.

The documentation is tested (`tests/unit/test_docs.py`). When you change the code, change these with it:

| Changed | Update |
|---|---|
| An option in `src/datalyst/config` | Run `datalyst config options --markdown` and replace the tables in `docs/settings.md` |
| An API route or a command | `docs/api.md` |
| A `DATALYST_...` variable | `docs/settings.md` |
