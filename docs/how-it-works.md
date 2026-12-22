# How it works

```
 browser, AI tools ──► proxy ──► web app (Streamlit)
                         │            │
                         └──► API (FastAPI) ──► your databases (read-only)
                                      │                  ▲
                                  metastore ◄──── worker ┘
                                 (Postgres)
```

The API answers questions. The worker reads your databases in the background. Both keep what they learn in the metastore, so either can run in several copies.

## From question to answer

```
question ─► complete it ─► find tables ─► write query ─► check ─► run ─► answer
                                              ▲            │       │
                                              └── repair ◄─┴───────┘
```

1. **Complete the question.** "And by month?" becomes a full question, using the chat so far.
2. **Find the tables.** Keyword search, search by meaning, matching values, saved examples and glossary terms each suggest tables. With many candidates, the AI model picks. Tables needed to join them are added.
3. **Write the query**, with the tables' structure, descriptions, joins and your instructions.
4. **Check it.** It must only read, and every table and column must exist. If not, the reason goes back to the model.
5. **Run it.** A failed query is repaired, with 3 attempts in all. If a table or column has disappeared, Datalyst reads the structure again first.

## Learning your data

The worker checks each database every 5 minutes with one query, and reads only the tables that changed. For each table it:

- **profiles the columns:** empty values, ranges, examples, and meaning, such as an email, an amount in cents, or a date kept as text;
- **finds joins** nobody declared, from names such as `cust_ref` and `cust_id`, and confirms them by comparing values. In our 40-table test database it finds all 42 joins and no false ones;
- **writes descriptions** with the AI model where people wrote none. Text written by people always wins.

## Safety

Datalyst doesn't trust the AI model to behave. Three layers each block writes:

1. **The query is parsed**, not searched for words. Only a single reading statement passes. Functions that read files, wait or reach other servers are refused. MongoDB queries are read as plain values and never run as JavaScript.
2. **The session is read-only**, with a time limit (30 seconds) and a row limit (1,000). SQL Server has no such session, so every query is rolled back.
3. **The login should be read-only.** You set this up, as shown in [Connecting databases](databases.md).

Uploaded files are read by a locked-down DuckDB that can open only that source's folder.

## Traces

Every question and background job is recorded: each step, AI call and query, with times, token counts and log lines. **Query and details → How it was answered** shows it for one answer, and **Activity** lists them all. People see their own, admins see everyone's.

Traces are kept for 14 days in the metastore. Under **Advanced → Activity records** you can change this, leave out the messages sent to the AI model, or turn recording off.

They follow the [OpenTelemetry](https://opentelemetry.io) conventions. To also send them to Jaeger, Grafana Tempo or another collector, set this in `deploy/.env`:

```dotenv
OTEL_EXPORTER_OTLP_ENDPOINT=http://your-collector:4318
```
