# Contributing

Issues and pull requests are welcome.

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

To test another version, set its image, such as `MYSQL_IMAGE=mariadb:11.4 docker compose up -d mysql`. CI tests every supported version.

Before opening a pull request:

```bash
uv run ruff check . && uv run ruff format .
```

## Where things are

| Folder | Holds |
|---|---|
| `src/datalyst/agent` | The steps from question to answer, and the prompts |
| `src/datalyst/api` | The HTTP API |
| `src/datalyst/catalog` | What is known about each database, and finding tables |
| `src/datalyst/connectors` | One folder per database |
| `src/datalyst/enrichment` | Profiling, joins, descriptions |
| `src/datalyst/mcp_server` | The MCP server for AI tools |
| `src/datalyst/metastore` | Datalyst's own tables |
| `src/datalyst/services` | Sign-in, settings, questions |
| `src/datalyst/sync` | The background worker |
| `ui` | The web app, which only talks to the API |
| `deploy` | The production setup |
| `evals` | Measuring accuracy |

To add a database, implement `DataSource` and register its address with `@register_connector`. The existing folders in `connectors` show how.

To change the metastore's tables, add the next numbered file in `src/datalyst/metastore/migrations`.

## Release

1. Set the new version in `pyproject.toml` and `src/datalyst/__init__.py`, run `uv lock`, and merge.
2. Tag that commit on `main`, such as `v0.2.0`, and push the tag.
3. GitHub builds the image for Intel and ARM, starts it, and publishes it if it answers. Then write the release notes.

A tag such as `v0.2.0-rc.1` publishes a trial that doesn't become `latest`.
