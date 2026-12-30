"""The eval sets and the databases they ask about.

* ``erp``: our own questions (evals/sets/erp.yaml) on the messy ERP test
  database from tests/fixtures/erp.sql.
* ``shop``: our own questions (evals/sets/shop.yaml) on the documented shop
  database from tests/fixtures/shop.sql, with a business term.
* ``bird``: BIRD mini-dev, PostgreSQL version (500 questions, 11 databases).
  Download it from https://github.com/bird-bench/mini_dev and pass the folder
  that holds ``MINIDEV`` and ``MINIDEV_postgresql``. The dump puts all 75 tables
  in one schema; setup moves each BIRD database into its own schema so each one
  is a separate data source, as it would be in a real installation.
"""

import json
import random
import shutil
import subprocess
from collections import defaultdict
from collections.abc import Callable, Sequence
from pathlib import Path

import psycopg
from psycopg import sql

from evals.cases import EvalCase, load_bird, load_terms, load_yaml
from evals.runner import (
    EvalDatabase,
    create_database,
    database_exists,
    grant_read_only,
    with_database,
)

ROOT = Path(__file__).parents[1]
ERP_SET = ROOT / "evals" / "sets" / "erp.yaml"
ERP_FIXTURE = ROOT / "tests" / "fixtures" / "erp.sql"
ERP_DATABASE = "eval_erp"
SHOP_SET = ROOT / "evals" / "sets" / "shop.yaml"
SHOP_FIXTURE = ROOT / "tests" / "fixtures" / "shop.sql"
SHOP_DATABASE = "eval_shop"
BIRD_DATABASE = "eval_bird"


def erp_setup(admin_url: str, log: Callable[[str], None] = print) -> None:
    _load_fixture(admin_url, ERP_DATABASE, ERP_FIXTURE, log)


def shop_setup(admin_url: str, log: Callable[[str], None] = print) -> None:
    _load_fixture(admin_url, SHOP_DATABASE, SHOP_FIXTURE, log)


def _load_fixture(
    admin_url: str, database: str, fixture: Path, log: Callable[[str], None]
) -> None:
    url = create_database(admin_url, database, replace=True)
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(fixture.read_text())
    grant_read_only(url)
    log(f"Loaded {database}")


def erp_databases(admin_url: str) -> dict[str, EvalDatabase]:
    return {"erp": EvalDatabase("erp", with_database(admin_url, ERP_DATABASE))}


def erp_cases() -> list[EvalCase]:
    return load_yaml(ERP_SET)


def shop_databases(admin_url: str) -> dict[str, EvalDatabase]:
    url = with_database(admin_url, SHOP_DATABASE)
    return {"shop": EvalDatabase("shop", url, terms=load_terms(SHOP_SET))}


def shop_cases() -> list[EvalCase]:
    return load_yaml(SHOP_SET)


def bird_tables(bird_dir: Path) -> dict[str, list[str]]:
    tables = json.loads((bird_dir / "MINIDEV" / "dev_tables.json").read_text())
    return {
        db["db_id"]: [name.lower() for name in db["table_names_original"]]
        for db in tables
    }


def bird_setup(
    admin_url: str,
    bird_dir: Path,
    *,
    container: str = "datalyst-metastore",
    log: Callable[[str], None] = print,
) -> None:
    """Load the dump with psql (local, or inside the compose container), then
    move each BIRD database's tables into a schema of its own."""
    dump = bird_dir / "MINIDEV_postgresql" / "BIRD_dev.sql"
    url = create_database(admin_url, BIRD_DATABASE, replace=True)
    log(f"Loading {dump} (about a minute)...")
    if shutil.which("psql"):
        command = ["psql", "-q", "-d", url, "-f", str(dump)]
        subprocess.run(command, check=True, capture_output=True)
    else:
        user = psycopg.conninfo.conninfo_to_dict(admin_url).get("user", "postgres")
        command = [
            "docker", "exec", "-i", container,
            "psql", "-q", "-U", user, "-d", BIRD_DATABASE,
        ]  # fmt: skip
        with dump.open("rb") as stdin:
            subprocess.run(command, stdin=stdin, check=True, capture_output=True)
    schemas = bird_tables(bird_dir)
    with psycopg.connect(url, autocommit=True) as conn:
        for db, tables in schemas.items():
            conn.execute(
                sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(db))
            )
            for table in tables:
                conn.execute(
                    sql.SQL("ALTER TABLE public.{} SET SCHEMA {}").format(
                        sql.Identifier(table), sql.Identifier(db)
                    )
                )
    grant_read_only(url, list(schemas))
    log(f"Loaded {BIRD_DATABASE}: {len(schemas)} databases as schemas")


def bird_databases(admin_url: str, bird_dir: Path) -> dict[str, EvalDatabase]:
    url = with_database(admin_url, BIRD_DATABASE)
    return {db: EvalDatabase(db, url, [db]) for db in bird_tables(bird_dir)}


def bird_cases(bird_dir: Path) -> list[EvalCase]:
    return load_bird(bird_dir / "MINIDEV" / "mini_dev_postgresql.json")


def sample(cases: Sequence[EvalCase], size: int, seed: int = 7) -> list[EvalCase]:
    """A fixed sample spread evenly over the databases: shuffle with a seed, then
    take one case per database in turn."""
    by_db: dict[str, list[EvalCase]] = defaultdict(list)
    shuffled = list(cases)
    random.Random(seed).shuffle(shuffled)
    for case in shuffled:
        by_db[case.db].append(case)
    picked: list[EvalCase] = []
    queues = [by_db[db] for db in sorted(by_db)]
    while len(picked) < size and any(queues):
        for queue in queues:
            if queue and len(picked) < size:
                picked.append(queue.pop(0))
    return picked


def is_ready(admin_url: str, database: str) -> bool:
    return database_exists(admin_url, database)
