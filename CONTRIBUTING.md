# Contributing

Issues and pull requests are welcome, from people and from people who work with an AI agent. An agent starts with [AGENTS.md](AGENTS.md).

- [Report a problem or suggest something](#report-a-problem-or-suggest-something)
- [Set up](#set-up)
- [Test](#test)
- [Change the code](#change-the-code)
- [Open a pull request](#open-a-pull-request)
- [Release](#release)

## Report a problem or suggest something

[Open an issue](https://github.com/mohdfurkan4903/datalyst/issues/new/choose). For a problem, say what you did, what you expected and what happened, with the version of Datalyst and the kind of database. Take passwords, keys and private data out of logs and screenshots first.

For a larger change, open an issue before you write code. It would be a pity to turn down finished work because it doesn't fit.

## Set up

You need Python 3.12 or later, [uv](https://docs.astral.sh/uv/) and Docker.

```bash
uv sync --all-extras
```

```bash
cp .env.example .env
```

Start Datalyst's own database, then create its tables:

```bash
docker compose up -d --wait metastore
```

```bash
uv run datalyst migrate
```

Run each of these in its own terminal, then open `http://localhost:8501`:

```bash
uv run datalyst api --port 8000
```

```bash
uv run datalyst worker
```

```bash
DATALYST_UI_API_URL=http://localhost:8000 uv run streamlit run ui/app.py
```

The API's documentation is at `http://localhost:8000/docs`.

## Test

Unit tests need no database:

```bash
uv run pytest tests/unit -n 4
```

Integration tests make their own temporary databases. Start the ones you need, or all of them with `docker compose up -d` (SQL Server and Oracle take about 2 GB of memory each):

```bash
uv run pytest tests/integration --databases postgres -n 4 --dist loadgroup
```

`--databases` takes `postgres`, `mysql`, `sqlserver`, `oracle`, `clickhouse` and `mongodb`, separated by commas.

A database that isn't running is skipped. These variables change what the tests use:

| Variable | Does |
|---|---|
| `POSTGRES_IMAGE`, `MYSQL_IMAGE`, `SQLSERVER_IMAGE`, `ORACLE_IMAGE`, `CLICKHOUSE_IMAGE`, `MONGODB_IMAGE` | The version Docker Compose starts, such as `MYSQL_IMAGE=mariadb:11.4 docker compose up -d mysql` |
| `METASTORE_COMMAND` | How the metastore's Postgres starts. CI uses it to skip waiting for the disk, which is only safe for data you can lose |
| `DATALYST_TEST_POSTGRES_URL` | Admin address of the Postgres that holds the metastore of the tests |
| `DATALYST_TEST_SOURCE_POSTGRES_URL` | Another Postgres to test as a data source. Default: the same one |
| `DATALYST_TEST_MYSQL_URL`, `DATALYST_TEST_SQLSERVER_URL`, `DATALYST_TEST_ORACLE_URL`, `DATALYST_TEST_CLICKHOUSE_URL`, `DATALYST_TEST_MONGODB_URL` | Admin address of each other database. Default: the one Docker Compose starts |
| `DATALYST_TEST_TLS_POSTGRES_IMAGE`, `DATALYST_TEST_TLS_MYSQL_IMAGE`, `DATALYST_TEST_TLS_MARIADB_IMAGE`, `DATALYST_TEST_TLS_SQLSERVER_IMAGE`, `DATALYST_TEST_TLS_CLICKHOUSE_IMAGE`, `DATALYST_TEST_TLS_MONGODB_IMAGE` | The version of the servers that the encrypted-connection tests start themselves |
| `DATALYST_TEST_REQUIRE_DATABASES` | `1` makes a missing database fail the tests instead of being skipped |

The tests create and drop databases and users, so never point them at a server with real data. CI tests every supported version.

Before opening a pull request:

```bash
uv run ruff check . && uv run ruff format .
```

## Change the code

[Architecture](docs/architecture.md) explains the parts and [where the code is](docs/architecture.md#where-the-code-is). [Changing the code](docs/changing-code.md) has a recipe for each common change, such as a setting, a route, a page or a database, and shows how to test it.

### Code style

Write code that a person, or a small AI model, can understand and change without asking anyone. Prefer the simple solution.

The measure is whether someone who has never seen the code can read it once from top to bottom, understand it and change it safely. The number of lines is only a hint where to look: a short file can be hard to read, and moving tangled code into more files doesn't make it simpler.

- **Names explain the code.** Say what a function does and what a value is: `remove_speckle`, `is_too_small`, `pixels_per_point`. No abbreviations.
- **Logic is easy to follow.** Return early, name a condition that needs thinking about, and list cases in a `match` or a table instead of nesting them.
- **One rule has one place.** Someone who changes it should not have to look for a second copy.
- **One job per file and per function.** Keep a file under 200 lines and a function under 50. If it needs an "and" to describe it, split it.
- **Parts stay independent.** A file imports only what it uses, never another file's `_private` names, and two files never import each other.
- **SOLID, without ceremony.** One reason to change per class. A new database or option is a new file or a new entry, not another `if kind == ...`. Every implementation keeps the promises of its interface. Pass in what the code needs and nothing more. Inner parts (`core`, then `services`) never import outer ones (`api`, `mcp_server`, `ui`). No interface or layer that nobody needs yet.
- **No comments that repeat the code.** A better name replaces them. Keep a comment only for what the code can't show, such as a trap (`# WARNING: ...`) or the reason for an unusual choice. A docstring is for what the name and types leave open.
- **Limits have a name**, at the top of the file. A number that is used once may stay in a line whose name says what it decides: `is_close = gap < 0.4 * line.height`.
- **Behaviour changes and cleanups are separate pull requests**, and a cleanup proves that results stay the same.

`tests/unit/test_code_style.py` checks this in the folders that already follow it. Older code doesn't everywhere: when you clean up a folder, add it there.

## Open a pull request

1. Start a branch from the newest `main`, named after the kind of change: `fix/...`, `feature/...`, `refactor/...` or `docs/...`.
2. Make one change per pull request. A bug fix, a cleanup and a new feature are three.
3. Test it: the commands in [Test](#test), and [the browser](docs/changing-code.md#look-at-it-in-the-browser) if people see the change. A bug fix brings a test that fails without it.
4. Update the documentation. The tests check that every option, variable, API route, command and link is right.
5. Read your own change once more from top to bottom (`git diff origin/main`), as if somebody else had written it.
6. Push the branch and open the pull request. The form asks for what reviewers need.

**Title and commits** say what is better for the person who uses Datalyst, in one line that starts with a verb: "Explain wrong addresses when a data source is edited", not "Update sources.py". The text below says why. Whoever opens the pull request is its author and answers for it, so commits don't name an AI tool as author.

**The description** has:

- What was wrong or missing, and what happens now.
- How you tested it, with the real results. Say what you did **not** test.
- A screenshot, if a page looks different.
- For a cleanup: how you made sure that results stay the same.

**Before it is merged,** all checks on GitHub must pass, and the maintainer reviews it. The checks run the unit tests, the integration tests on every supported version of every database, and build the Docker image. If one fails, read its log and fix the cause. Run a check again only when its failure clearly has nothing to do with your change, and say so.

**Reviewers ask,** in this order: Does it do what it says? Can it break something else, or lose data? Is it tested, including what goes wrong? Can somebody who has never seen the code understand it? Is there a simpler way?

## Release

1. Set the new version in `pyproject.toml` and `src/datalyst/__init__.py`, run `uv lock`, and merge.
2. Tag that commit on `main`, such as `v0.2.0`, and push the tag.
3. GitHub builds the image for Intel and ARM, starts it, and publishes it if it answers. Then write the release notes.

A tag such as `v0.2.0-rc.1` publishes a trial that doesn't become `latest`.
