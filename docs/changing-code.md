# Changing the code

Recipes for the most common changes, how to test them, and what often goes wrong. [Architecture](architecture.md) explains how the parts work, and [Contributing](../CONTRIBUTING.md) has the setup, the code style and the pull request rules.

- [Recipes](#recipes)
- [Write a test](#write-a-test)
- [Look at it in the browser](#look-at-it-in-the-browser)
- [What often goes wrong](#what-often-goes-wrong)

## Recipes

Each one lists the places to change, in order. The best guide is always the existing code next to it.

### Something that already exists

1. Find everyone who uses it: `git grep` its name in `src`, `ui`, `tests` and `docs`. For an API route, search for its path too: the web app calls it in `ui/client`, and the pages call that.
2. Look at what they pass. A new default changes nothing for a caller that always sends its own value.
3. Change all of them in the same pull request, or say in it which ones stay as they are.
4. Programs of other people use the API. Adding to a route is fine; ask before you rename or remove something.

### A setting

Example to copy: `sync.poll_interval_seconds`. Find its places with `git grep poll_interval_seconds`.

1. Add the field with its default and limits to `src/datalyst/config/settings.py`. `sync_poll_interval_seconds` is the option `sync.poll_interval_seconds`.
2. Add an `Option` with a one-line description to the right file in `src/datalyst/config/options`.
3. Name it for people in `LABELS` in `ui/views/settings/texts.py`.
4. Use it where it is needed. In a route that is `app.config.current().sync_poll_interval_seconds`. Settings can change while the server runs, so read it each time and don't keep a copy.
5. [Check who else decides this](#something-that-already-exists): a caller that passes its own value ignores the setting.
6. Write the tables in `docs/settings.md` again:

```bash
{ sed '/^### Model that answers questions$/,$d' docs/settings.md; uv run datalyst config options --markdown; } > settings.tmp && mv settings.tmp docs/settings.md
```

Tests: one that changes the setting and sees the behaviour change, such as in `tests/integration/test_api.py`. `tests/unit/test_config.py`, `tests/unit/test_ui.py` and `tests/unit/test_docs.py` check that no step was forgotten.

### An API route

Example to copy: `src/datalyst/api/routers/memory.py`.

1. Put what the route does into `src/datalyst/services`, so the MCP server can use it too. A plain read or write can use the metastore directly.
2. Describe the request in `src/datalyst/api/schemas.py`.
3. Add the route to its file in `src/datalyst/api/routers`. It takes `CurrentUser`, or `Admin` when only admins may use it. A new file must also be included in `src/datalyst/api/app.py`.
4. For a mistake of the caller, raise one of the errors in `src/datalyst/core/exceptions.py`. The API turns it into the right status and message.
5. Add it to `docs/api.md`, and to `ui/client` if the web app needs it.

Tests: `tests/integration/test_api.py`. Test what a user without access gets, too.

### A page or part of the web app

Example to copy: `ui/views/memory.py`, or the folder `ui/views/users` for a page with several parts.

1. Pages are in `ui/views`. They get data only through `ui/client`, with `call(...)` or `needed(...)` from `ui/session`, which show errors to the person.
2. A new page is also added to `ui/navigation.py`, with its path in `PAGE_PATHS`.
3. Colors and fonts come from `.streamlit/config.toml`. Never set them on a page.
4. Look at it [in the browser](#look-at-it-in-the-browser), on a phone's width too.

Tests: the `tests/unit/test_ui*.py` files.

### A tool for AI apps (MCP)

Example to copy: `src/datalyst/mcp_server/tools/list_sources.py`.

1. Add a file with an `add_...` function to `src/datalyst/mcp_server/tools`, and call that function in `src/datalyst/mcp_server/server.py`.
2. Run the work with `caller.run`, which checks who is asking and explains errors.
3. Write the description for a model that has never seen Datalyst: when to use the tool, and what each parameter takes.
4. Add it to the table in `docs/ai-tools.md`.

Tests: `tests/unit/test_mcp_server.py` and `tests/integration/test_mcp.py`.

### A kind of database

Example to copy: the folder `src/datalyst/connectors/mysql`.

1. Make a folder in `src/datalyst/connectors` with a class that implements `DataSource` and `CatalogIntrospector` from `src/datalyst/core/interfaces.py`. Queries go through a validator, a read-only connection, a time limit and a row limit.
2. Register its address with `@register_connector` in `src/datalyst/connectors/registry.py`, and name it in the message there.
3. Add an entry to `DATABASES` in `ui/views/connection_form/databases.py`.
4. Add the server to `docker-compose.yml`, its name to `OTHER_DATABASES` in `tests/integration/conftest.py`, and its versions to `.github/workflows/ci.yml`.
5. Add the folder to `CLEAN_FOLDERS` in `tests/unit/test_code_style.py`.
6. Explain the read-only login and the encryption in `docs/databases.md`, and list the versions in `README.md`.

Tests: like `tests/unit/test_mysql.py`, `tests/integration/test_mysql_connector.py` and `tests/integration/test_mysql_sync.py`.

### The metastore's tables

1. Add the next numbered file to `src/datalyst/metastore/migrations`, such as `0003_short_name.sql`. Never change a file that is already on `main`: installations have run it.
2. Change the repository in `src/datalyst/metastore/repositories` that reads those tables. SQL for the metastore belongs only there.
3. The change must keep the data of an existing installation. Say in the pull request how you tested that.

Tests: `tests/unit/test_migrator.py` and `tests/integration/test_metastore.py`.

### What the AI model is told

The prompts are in `src/datalyst/agent/prompts`. Tests can't show whether answers get better, so also run an [evaluation](../evals/README.md) before and after, and put both numbers in the pull request.

## Write a test

| The change is in | Test in | It uses |
|---|---|---|
| Logic without a database | `tests/unit` | Plain values, and the fakes in `tests/unit/fakes.py` |
| The web app | `tests/unit/test_ui*.py` | `_page` and `FakeClient` in `tests/unit/test_ui.py` |
| The API or the metastore | `tests/integration` | The fixtures `api`, `admin`, `analyst` and `metastore` in `tests/integration/conftest.py`, and the helpers in `tests/integration/api_client.py` |
| A connector | `tests/integration` | A real database with sample data, such as the fixture `mysql_source` |

- The name says what must be true: `test_jobs_of_a_crashed_worker_are_recovered`.
- Test what a person or a caller notices, not how the code does it.
- Think about the edges: nothing, one, very many, wrong type, no access, twice at once, and the server gone.
- **A test for a bug must fail without the fix.** Check it: take the fix out, run the test, put the fix back.
- Don't wait with a fixed `sleep` for something to happen. Wait until it has happened, with a time limit.
- No test needs the internet or a real key.

Run one test by a part of its name:

```bash
uv run pytest tests/unit/test_core.py -q -k rows
```

## Look at it in the browser

Start the three programs as in [Contributing: Set up](../CONTRIBUTING.md#set-up) and open `http://localhost:8501`. The first visitor creates the admin account.

For data to look at, choose **Data**, **Add data**, **Upload a file**, and take a small CSV file. Asking questions also needs an AI model, which an admin sets in the web app; [Ollama](https://ollama.com) runs one on your computer without a key.

Check:

- The thing you changed, by using it like a person would, and by doing it wrong on purpose.
- The same page as a user who isn't an admin.
- A narrow window, as on a phone.
- The terminals of the three programs: no traceback.

## What often goes wrong

| What you see | Why, and what to do |
|---|---|
| Many integration tests are skipped | The database isn't running. Start it with `docker compose up -d --wait metastore`, or the one you need |
| `test_docs.py` fails after an unrelated-looking change | A route, option, variable or link isn't in the documentation yet. The message names it |
| `test_code_style.py` fails | A file or function is too long, two files import each other, or an inner part imports an outer one. Split by job, not at a line number |
| The web app doesn't show a change in `src` | Only `ui` reloads by itself. Restart the API and the worker |
| Something typed or shown on a page disappears | Streamlit runs the page again from the top at every click. Keep what must stay in `st.session_state` |
| It works in PostgreSQL but not elsewhere | Upper and lower case, dates, empty text and row limits differ. Run the tests of the other databases |
