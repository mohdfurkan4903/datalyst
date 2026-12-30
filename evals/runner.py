"""Run eval cases through the real analyst and score them by execution.

Each eval database becomes a data source in a separate eval metastore, synced
and profiled by the real sync worker (descriptions and embeddings too, if the
settings turn them on). Then every question goes through ``AnalystService.ask``,
the same path the API uses. The predicted and the reference SQL are both run
again on an owner connection without the analyst's row cap, and compared.
"""

import json
import logging
import re
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
import sqlglot
from psycopg import sql
from sqlglot import exp

from datalyst.bootstrap import build_service, build_worker
from datalyst.core.exceptions import NotFoundError
from datalyst.core.models import DataSourceInfo, GlossaryTerm, TableRef
from datalyst.metastore import Metastore
from datalyst.services import AnalystService, ConfigService
from datalyst.sync import profile_table_request
from evals.cases import EvalCase
from evals.compare import exact_match, lenient_match

logger = logging.getLogger(__name__)

READ_ONLY_ROLE = "datalyst_eval_ro"
READ_ONLY_PASSWORD = "datalyst_eval_ro"
MAX_ROWS = 100_000
QUERY_TIMEOUT_MS = 60_000
RATE_LIMITED = re.compile(r"\b429\b|rate limit|quota|too many requests", re.IGNORECASE)
# Without these the analyst would see no tables at all.
BLOCKING_JOBS = {"check_source", "sync_tables"}


def with_database(url: str, database: str, read_only: bool = False) -> str:
    parts = urlsplit(url)
    netloc = parts.netloc
    if read_only:
        netloc = f"{READ_ONLY_ROLE}:{READ_ONLY_PASSWORD}@{parts.hostname}:{parts.port or 5432}"
    return urlunsplit(parts._replace(path=f"/{database}", netloc=netloc))


def database_exists(admin_url: str, database: str) -> bool:
    with psycopg.connect(admin_url, autocommit=True) as conn:
        return bool(
            conn.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s", (database,)
            ).fetchone()
        )


def create_database(admin_url: str, database: str, *, replace: bool = False) -> str:
    with psycopg.connect(admin_url, autocommit=True) as conn:
        if replace:
            conn.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                    sql.Identifier(database)
                )
            )
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
    return with_database(admin_url, database)


def grant_read_only(owner_url: str, schemas: Sequence[str] = ("public",)) -> None:
    """A read-only login, like the one a real installation would give Datalyst."""
    database = urlsplit(owner_url).path.lstrip("/")
    role = sql.Identifier(READ_ONLY_ROLE)
    with psycopg.connect(owner_url, autocommit=True) as conn:
        conn.execute(
            sql.SQL(
                "DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = {r}) "
                "THEN CREATE ROLE {i} LOGIN PASSWORD {p}; END IF; END $$"
            ).format(
                r=sql.Literal(READ_ONLY_ROLE),
                i=role,
                p=sql.Literal(READ_ONLY_PASSWORD),
            )
        )
        conn.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                sql.Identifier(database), role
            )
        )
        for schema in schemas:
            name = sql.Identifier(schema)
            conn.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(name, role))
            conn.execute(
                sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(
                    name, role
                )
            )
        conn.execute(
            sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(role)
        )
        conn.execute("ANALYZE")


@dataclass
class EvalDatabase:
    """One database the cases ask about: its source name in the metastore and an
    owner URL for running the reference SQL."""

    name: str
    owner_url: str
    schemas: list[str] = field(default_factory=lambda: ["public"])
    terms: dict[str, str] = field(default_factory=dict)  # business terms to save

    @property
    def read_only_url(self) -> str:
        return with_database(
            self.owner_url, urlsplit(self.owner_url).path.lstrip("/"), read_only=True
        )


def prepare_sources(
    metastore: Metastore,
    config: ConfigService,
    databases: dict[str, EvalDatabase],
    *,
    resync: bool = False,
    log: Callable[[str], None] = print,
) -> dict[str, DataSourceInfo]:
    """Register each database as a source and run the sync worker until every
    job (sync, profile, relationships, descriptions, embeddings) is done."""
    started = datetime.now(UTC)
    sources = {}
    for key, db in databases.items():
        try:
            source = metastore.sources.get_by_name(db.name)
            fresh = False
        except NotFoundError:
            source = metastore.sources.create(
                db.name, "postgres", db.read_only_url, include_schemas=db.schemas
            )
            fresh = True
        sources[key] = source
        for term, definition in db.terms.items():
            metastore.knowledge.save_term(
                source.id, GlossaryTerm(term=term, definition=definition)
            )
        if fresh or resync:
            metastore.sources.request_check(source.id)
        if resync and not fresh:
            _profile_again(metastore, source.id)
    worker = build_worker(metastore, config)
    try:
        total = 0
        while True:
            done = worker.drain(limit=100_000)
            total += done
            with metastore.pool.connection() as conn:
                waiting = conn.execute(
                    "UPDATE sync_jobs SET run_after = now() "
                    "WHERE status = 'queued' AND run_after > now()"
                ).rowcount
            if not done and not waiting:
                break
            log(f"  sync: {total} jobs done")
    finally:
        worker.close()
    with metastore.pool.connection() as conn:
        failed = conn.execute(
            "SELECT kind, error FROM sync_jobs WHERE status = 'failed' "
            "AND finished_at >= %s AND source_id = ANY(%s)",
            (started, [s.id for s in sources.values()]),
        ).fetchall()
    for job in failed:
        log(f"  {job['kind']} failed: {job['error']}")
    if any(job["kind"] in BLOCKING_JOBS for job in failed):
        raise RuntimeError("Syncing a source failed; the scores would be meaningless.")
    return sources


def _profile_again(metastore: Metastore, source_id: int) -> None:
    """Profile every table again, so profiler changes apply to a synced source."""
    with metastore.pool.connection() as conn:
        rows = conn.execute(
            "SELECT schema_name, name FROM catalog_tables "
            "WHERE source_id = %s AND removed_at IS NULL",
            (source_id,),
        ).fetchall()
    metastore.jobs.enqueue_many(
        profile_table_request(
            source_id, TableRef(schema_name=r["schema_name"], name=r["name"])
        )
        for r in rows
    )


@dataclass
class CaseResult:
    id: str
    db: str
    difficulty: str
    question: str
    gold_sql: str
    predicted_sql: str | None
    agent_error: str | None
    eval_error: str | None
    exact: bool
    lenient: bool
    category: str
    gold_tables: list[str]
    seen_tables: list[str]
    attempts: int
    duration_ms: float
    gold_rows: int | None
    predicted_rows: int | None


def run_query(db: "EvalDatabase", query: str) -> list[tuple]:
    with psycopg.connect(db.owner_url, autocommit=False) as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        conn.execute(f"SET LOCAL statement_timeout = {QUERY_TIMEOUT_MS}")
        conn.execute(
            sql.SQL("SET LOCAL search_path TO {}").format(
                sql.SQL(", ").join(map(sql.Identifier, [*db.schemas, "public"]))
            )
        )
        cur = conn.execute(query)
        rows = cur.fetchmany(MAX_ROWS + 1) if cur.description else []
        conn.rollback()
    if len(rows) > MAX_ROWS:
        raise RuntimeError(f"more than {MAX_ROWS} rows")
    return [tuple(row) for row in rows]


def table_names(query: str) -> list[str]:
    try:
        tree = sqlglot.parse_one(query, read="postgres")
    except sqlglot.errors.ParseError:
        return []
    ctes = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    names = {t.name.lower() for t in tree.find_all(exp.Table) if t.name}
    return sorted(names - ctes)


def categorize(result: CaseResult) -> str:
    if result.exact:
        return "correct"
    if result.eval_error and result.predicted_sql is None:
        return "eval_error"
    seen = {t.rsplit(".", 1)[-1].lower() for t in result.seen_tables}
    retrieval_miss = bool(seen) and not set(result.gold_tables) <= seen
    if result.predicted_sql is None or result.agent_error:
        if result.agent_error and result.agent_error.startswith("Declined"):
            return "declined"
        return "retrieval_miss" if retrieval_miss else "sql_error"
    if result.lenient:
        return "presentation"
    if retrieval_miss:
        return "retrieval_miss"
    return "wrong_result"


def evaluate(
    service: AnalystService, case: EvalCase, db: EvalDatabase, with_evidence: bool
) -> CaseResult:
    start = time.perf_counter()
    agent_error = eval_error = None
    predicted_sql = None
    seen: list[str] = []
    attempts = 0
    try:
        answer = service.ask(case.prompt(with_evidence))
        predicted_sql = answer.query
        agent_error = answer.error
        seen = answer.tables
        attempts = answer.attempts
    except Exception as e:  # noqa: BLE001 - a crash is a finding, not a stop
        agent_error = f"crash: {type(e).__name__}: {e}"
    if agent_error and RATE_LIMITED.search(agent_error):
        raise QuotaExhausted(agent_error)
    duration_ms = round((time.perf_counter() - start) * 1000, 1)

    gold_rows = predicted_rows = None
    exact = lenient = False
    try:
        gold = run_query(db, case.sql)
        gold_rows = len(gold)
    except (psycopg.Error, RuntimeError) as e:
        gold = None
        eval_error = f"reference SQL failed: {e}"
    if gold is not None and predicted_sql and not agent_error:
        try:
            predicted = run_query(db, predicted_sql)
            predicted_rows = len(predicted)
            exact = exact_match(predicted, gold)
            lenient = exact or lenient_match(predicted, gold)
        except (psycopg.Error, RuntimeError) as e:
            eval_error = f"predicted SQL failed on re-run: {e}"

    result = CaseResult(
        id=case.id,
        db=case.db,
        difficulty=case.difficulty,
        question=case.prompt(with_evidence),
        gold_sql=case.sql,
        predicted_sql=predicted_sql,
        agent_error=agent_error,
        eval_error=eval_error,
        exact=exact,
        lenient=lenient,
        category="",
        gold_tables=table_names(case.sql),
        seen_tables=seen,
        attempts=attempts,
        duration_ms=duration_ms,
        gold_rows=gold_rows,
        predicted_rows=predicted_rows,
    )
    result.category = categorize(result)
    return result


class QuotaExhausted(RuntimeError):
    """The LLM provider refused for rate or quota limits: the case was not
    really asked, so it is not recorded and a later run picks it up."""


def done_ids(path: Path) -> set[str]:
    if not path.exists():
        return set()
    return {json.loads(line)["id"] for line in path.read_text().splitlines() if line}


def run_cases(
    metastore: Metastore,
    config: ConfigService,
    cases: Sequence[EvalCase],
    databases: dict[str, EvalDatabase],
    sources: dict[str, DataSourceInfo],
    out: Path,
    *,
    workers: int = 4,
    with_evidence: bool = True,
    log: Callable[[str], None] = print,
) -> bool:
    """Run the cases not already in ``out`` (so a stopped run can resume) and
    append one JSON line per case. Returns False if the run stopped early
    because the LLM provider's limits were reached."""
    skip = done_ids(out)
    todo = [case for case in cases if case.id not in skip]
    log(f"{len(todo)} cases to run ({len(skip)} already in {out})")
    # Only the queries are graded: no need to pay for texts.
    settings = config.current().model_copy(update={"answers_in_words": False})
    services: dict[str, AnalystService] = {}
    lock = threading.Lock()

    def service_for(db: str) -> AnalystService:
        with lock:
            if db not in services:
                services[db] = build_service(settings, metastore, sources[db])
            return services[db]

    out.parent.mkdir(parents=True, exist_ok=True)
    correct = finished = 0
    try:
        with out.open("a") as sink, ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {
                pool.submit(
                    evaluate,
                    service_for(case.db),
                    case,
                    databases[case.db],
                    with_evidence,
                ): case
                for case in todo
            }
            for future in as_completed(futures):
                try:
                    result = future.result()
                except QuotaExhausted as e:
                    log(f"Stopped: the LLM provider's limit was reached ({e})")
                    pool.shutdown(wait=True, cancel_futures=True)
                    return False
                finished += 1
                correct += result.exact
                with lock:
                    sink.write(json.dumps(asdict(result), default=str) + "\n")
                    sink.flush()
                log(
                    f"[{finished}/{len(todo)}] {result.id} {result.category}"
                    f" ({correct / finished:.0%} so far)"
                )
        return True
    finally:
        for service in services.values():
            service.close()
