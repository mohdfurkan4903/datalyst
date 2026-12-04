# Evals

Measures how often Datalyst answers a question correctly, by running its SQL and
comparing the rows with a reference query's rows (execution accuracy).

Every question goes through the real product path: the database is a data
source in a separate eval metastore, synced and profiled by the sync worker,
and the question is asked through `AnalystService.ask`, as the API does.

## Sets

| set | questions | databases | what it tests |
|---|---:|---|---|
| `erp` | 25 | the messy ERP test DB (`tests/fixtures/erp.sql`) | cryptic names, no comments or foreign keys, dates as text, money in cents |
| `bird` | 500 | BIRD mini-dev, PostgreSQL version (11 databases) | the public text-to-SQL benchmark |

BIRD questions come with "evidence", a hint written by the annotator. The
standard BIRD setting includes it; `--no-evidence` leaves it out.

## Running

Needs the compose Postgres (`docker compose up -d`) and an LLM. Put the LLM
settings in a file outside the repo, for example `~/ws/datalyst-evals-data/.env`
(the default `--env-file`):

```
DATALYST__LLM__PROVIDER=groq
DATALYST__LLM__MODEL=openai/gpt-oss-20b
DATALYST__LLM__API_KEY=...
DATALYST__LLM__MAX_RETRIES=8
```

```bash
uv run python -m evals run erp
```

```bash
uv run python -m evals setup bird --bird-dir ~/ws/datalyst-evals-data/extracted/minidev
```

```bash
uv run python -m evals run bird --bird-dir ~/ws/datalyst-evals-data/extracted/minidev --sample 50
```

Useful options: `--db`, `--case` (repeatable), `--sample N` (a fixed sample spread
over the databases), `--workers`, `--describe` (let the worker write LLM
descriptions first), `--resync`. A run appends to its `--out` file and skips the
cases already in it, so a stopped run resumes.

Download BIRD mini-dev from https://github.com/bird-bench/mini_dev (about 800 MB;
CC BY-SA 4.0). Setup loads the dump with `psql`, or with `psql` inside the
`datalyst-metastore` container, and gives each BIRD database its own schema.

## Results

Each run writes `evals/results/<set>-<time>.jsonl` (one line per question) and a
Markdown report next to it with accuracy by difficulty and database, and every
failure with both queries. Outcomes:

- **correct**: same rows as the reference (BIRD's rule: row order is ignored).
- **presentation**: the right rows with extra or reordered columns.
- **retrieval_miss**: the model was never shown a table the answer needs.
- **wrong_result**: valid SQL, different rows.
- **sql_error**: no valid SQL after all repair attempts.
- **declined**: the analyst refused.

Free LLM tiers have tight limits (Groq's free tier: 1,000 requests a day and
8,000 tokens a minute), and a question takes 2 to 4 model calls, so use
`--sample` and `--workers 1` there.
