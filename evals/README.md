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
| `shop` | 40 | the documented shop test DB (`tests/fixtures/shop.sql`), with a business term for revenue | wrong numbers without an error: rows a join repeats, filters that belong to another figure, averages, shares, periods |
| `bird` | 500 | BIRD mini-dev, PostgreSQL version (11 databases) | the public text-to-SQL benchmark |

The shop's dates count back from the day it is loaded, so load it again with
`python -m evals setup shop` when that was long ago.

BIRD questions come with "evidence", a hint written by the annotator. The
standard BIRD setting includes it; `--no-evidence` leaves it out.

## Running

Needs the compose Postgres (`docker compose up -d`) and an LLM. Put the LLM
settings in a file outside the repo, for example `~/datalyst-evals-data/.env`
(the default for `--env-file`):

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
uv run python -m evals run shop
```

```bash
uv run python -m evals setup bird --bird-dir ~/datalyst-evals-data/extracted/minidev
```

```bash
uv run python -m evals run bird --bird-dir ~/datalyst-evals-data/extracted/minidev --sample 50
```

Useful options: `--db`, `--case` (repeatable), `--sample N` (a fixed sample spread
over the databases), `--workers`, `--describe` (let the worker write LLM
descriptions first), `--resync`. A run appends to its `--out` file and skips the
cases already in it, so a stopped run resumes.

These variables replace the defaults:

| Variable | Does |
|---|---|
| `DATALYST_EVAL_ENV_FILE` | The file with the LLM settings, as `--env-file` |
| `DATALYST_EVAL_BIRD_DIR` | The BIRD folder, as `--bird-dir` |
| `DATALYST_EVAL_ADMIN_URL` | Admin address of the Postgres that holds the test databases. Default: the compose one |
| `DATALYST_EVAL_METASTORE_URL` | The eval metastore. Default: a database `datalyst_eval` on that server |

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

Free LLM tiers have tight limits. Groq's free tier allows 8,000 tokens a
minute and 200,000 a day, which is about 60 questions a day. Use `--sample` and
`--workers 1` there. When a limit is hit the run stops without recording the
question; run the same command later to resume.

## Latest results

| Set | Model | Exact | Date |
|---|---|---:|---|
| ERP (25) | Groq `openai/gpt-oss-20b` | 88% | 2026-12-04 |
| ERP (25) | Claude, in a chat session | 100% | 2026-12-22 |
| BIRD, fixed sample (42 of 50 run) | Groq `openai/gpt-oss-20b` | 52% | 2026-12-04 |
| BIRD, fixed sample (50) | Claude, in a chat session | 82% | 2026-12-22 |

"In a chat session" means Claude was given Datalyst's own prompts by hand
instead of through its API. The Groq runs are older: several fixes since then
have not been measured with that model. The BIRD numbers come from a small
sample, so they can't be compared with the public leaderboard.
