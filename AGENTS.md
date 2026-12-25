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

Work in this order. Don't skip a step because the change looks small.

1. **Understand.** Find the place with [Where the code is](docs/architecture.md#where-the-code-is), and look for a recipe in [Changing the code](docs/changing-code.md). Read the file you will change, the files that use it (`git grep <name>`) and its tests.
2. **Branch.** `git switch -c fix/short-name origin/main`. Never work on `main`.
3. **Write a failing test first** when you fix a bug. Run it and see it fail for the right reason.
4. **Change as little as the task needs.** Follow the [rules](#rules). Leave unrelated code alone, and tell the user what you noticed there.
5. **Verify** with the [commands below](#verify). Read the output. Fix the cause of a failure, never the test, unless the test is wrong, and then say why.
6. **Update the documentation** in the same change ([what goes where](#documentation-that-belongs-to-the-change)).
7. **Open a pull request** the way [Contributing](CONTRIBUTING.md#open-a-pull-request) describes. Never push to `main`, and never merge without the maintainer's yes.

### Rules

The full list, with reasons, is in [Contributing: Code style](CONTRIBUTING.md#code-style). In short:

- The simplest code that does the job. No layer, option or fallback that nobody asked for.
- Names say what things are and do, without abbreviations. No comments that repeat the code.
- One job per file (under 200 lines) and per function (under 50 lines).
- One rule lives in one place. Search for an existing helper before you write one.
- Inner parts never import outer ones: `core`, then `connectors`, `metastore` and `catalog`, then `agent`, then `services`, then `mcp_server`, then `api`. `ui` talks to the server only through `ui/client`.
- No new dependency without asking the maintainer.
- Every text a person sees is plain English and says what they can do next.

Datalyst relies on these. A change that breaks one is wrong, even if all tests pass:

- **Users' data is only read.** Every query goes through the source's validator and a read-only connection.
- **Files from users are never opened in the server.** They are read in a separate, locked process (`src/datalyst/core/isolated.py`). Never run anything that comes from them.
- **People see only what they may use.** Every route takes `CurrentUser` or `Admin`, and checks access to the source.
- **Secrets stay secret.** Passwords, keys and tokens never go into logs, error messages, traces, tests or commits.
- **Nothing disappears without a word.** Don't swallow an error: handle it, or let it reach the person as a clear message.

### Verify

Setup is in [Contributing](CONTRIBUTING.md#set-up). While you work, run the tests of what you change:

```bash
uv run pytest tests/unit/test_config.py -q
```

Before you say that you are done, format the code, then all of the rest must pass:

```bash
uv run ruff format .
```

```bash
uv run ruff check .
```

```bash
uv run pytest tests/unit -q -n 4
```

```bash
docker compose up -d --wait metastore && uv run pytest tests/integration --databases postgres -q -n 4 --dist loadgroup
```

If you changed a connector, run its database too, such as `--databases mysql`. If you changed something people see, [open it in the browser](docs/changing-code.md#look-at-it-in-the-browser): tests don't show a broken page.

If a test fails that seems to have nothing to do with your change, find out: commit your work, run that test on `origin/main` in a second folder (`git worktree add ../datalyst-main origin/main`), and compare. If it fails there too, leave it alone and report it.

Then report honestly:

- Say which commands you ran and what they printed at the end, such as `3600 passed, 10 skipped`.
- Skipped is not passed. Name what was skipped, and what you could not test.
- Never state a number, a result or a cause that you didn't see. If you only suspect it, say so.

### Documentation that belongs to the change

The documentation is tested (`tests/unit/test_docs.py`).

| Changed | Update |
|---|---|
| An option in `src/datalyst/config` | The tables in `docs/settings.md`, with the command in [A setting](docs/changing-code.md#a-setting) |
| An API route or a command | `docs/api.md` |
| A `DATALYST_...` variable | `docs/settings.md`; for one that only tests use, `CONTRIBUTING.md` |
| Something people see or do in the web app | `docs/using.md` |
| How a part works, or a new folder | `docs/architecture.md` |

### Stop and ask the user

- The task can be read in two ways that lead to different code.
- It needs a new dependency, a change to the metastore's tables, or a change to what is sent to an AI provider.
- It would delete data, change a published API route, or weaken one of the promises above.
- You tried twice and don't know why it fails. Say what you tried and what you saw.
