"""Datalyst evals.

    uv run python -m evals setup erp
    uv run python -m evals setup shop
    uv run python -m evals setup bird --bird-dir PATH
    uv run python -m evals run erp
    uv run python -m evals run bird --bird-dir PATH --sample 50
    uv run python -m evals report evals/results/<file>.jsonl

The LLM comes from the usual ``DATALYST__LLM__*`` variables, read from the
environment or from ``--env-file``. Runs use their own metastore
(``DATALYST_EVAL_METASTORE_URL``) so they never touch a real installation.
"""

import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Annotated

import typer

from datalyst.metastore import Metastore
from datalyst.services import ConfigService
from evals import datasets
from evals.report import write_report
from evals.runner import create_database, database_exists, prepare_sources, run_cases

app = typer.Typer(no_args_is_help=True, add_completion=False)

ADMIN_URL = os.getenv(
    "DATALYST_EVAL_ADMIN_URL", "postgresql://datalyst:datalyst@localhost:5434/datalyst"
)
METASTORE_DB = "datalyst_eval"
RESULTS = Path(__file__).parent / "results"
DEFAULT_ENV_FILE = Path.home() / "ws" / "datalyst-evals-data" / ".env"

EnvFile = Annotated[
    Path | None,
    typer.Option(help="KEY=VALUE file with DATALYST__LLM__* settings."),
]
BirdDir = Annotated[
    Path | None,
    typer.Option(help="Folder holding MINIDEV and MINIDEV_postgresql."),
]


def load_env_file(path: Path | None) -> None:
    path = path or Path(os.getenv("DATALYST_EVAL_ENV_FILE", DEFAULT_ENV_FILE))
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


def _bird_dir(bird_dir: Path | None) -> Path:
    path = bird_dir or Path(os.getenv("DATALYST_EVAL_BIRD_DIR", ""))
    if not (path / "MINIDEV").is_dir():
        raise typer.BadParameter(
            "Pass --bird-dir (or DATALYST_EVAL_BIRD_DIR): the folder with MINIDEV."
        )
    return path


def _metastore() -> Metastore:
    url = os.getenv("DATALYST_EVAL_METASTORE_URL")
    if not url:
        if not database_exists(ADMIN_URL, METASTORE_DB):
            create_database(ADMIN_URL, METASTORE_DB)
        url = ADMIN_URL.rsplit("/", 1)[0] + f"/{METASTORE_DB}"
    metastore = Metastore.connect(url, max_size=20)
    metastore.migrate()
    return metastore


@app.command(help="Create and load the databases an eval set asks about.")
def setup(dataset: str, bird_dir: BirdDir = None) -> None:
    if dataset == "erp":
        datasets.erp_setup(ADMIN_URL)
    elif dataset == "shop":
        datasets.shop_setup(ADMIN_URL)
    elif dataset == "bird":
        datasets.bird_setup(ADMIN_URL, _bird_dir(bird_dir))
    else:
        raise typer.BadParameter("Choose erp, shop or bird.")
    typer.echo("Done. Sources are synced on the first run.")


@app.command(help="Ask every question and score the answers.")
def run(
    dataset: str,
    bird_dir: BirdDir = None,
    env_file: EnvFile = None,
    sample: Annotated[int, typer.Option(help="Run a fixed sample of N cases.")] = 0,
    db: Annotated[str | None, typer.Option(help="Only cases on this database.")] = None,
    case_id: Annotated[
        list[str] | None, typer.Option("--case", help="Only these case ids.")
    ] = None,
    workers: Annotated[int, typer.Option(help="Questions asked at once.")] = 1,
    evidence: Annotated[
        bool, typer.Option(help="Add BIRD's hint to the question (standard).")
    ] = True,
    describe: Annotated[
        bool, typer.Option(help="Let the sync worker write LLM descriptions.")
    ] = False,
    resync: Annotated[bool, typer.Option(help="Sync the sources again.")] = False,
    out: Annotated[Path | None, typer.Option(help="Results file to append to.")] = None,
) -> None:
    load_env_file(env_file)
    os.environ.setdefault("DATALYST__DESCRIBE__ENABLED", str(describe).lower())
    logging.basicConfig(level=logging.WARNING)

    if dataset == "erp":
        if not database_exists(ADMIN_URL, datasets.ERP_DATABASE):
            datasets.erp_setup(ADMIN_URL)
        databases = datasets.erp_databases(ADMIN_URL)
        cases = datasets.erp_cases()
    elif dataset == "shop":
        if not database_exists(ADMIN_URL, datasets.SHOP_DATABASE):
            datasets.shop_setup(ADMIN_URL)
        databases = datasets.shop_databases(ADMIN_URL)
        cases = datasets.shop_cases()
    elif dataset == "bird":
        path = _bird_dir(bird_dir)
        if not database_exists(ADMIN_URL, datasets.BIRD_DATABASE):
            raise typer.BadParameter("Run first: python -m evals setup bird")
        databases = datasets.bird_databases(ADMIN_URL, path)
        cases = datasets.bird_cases(path)
    else:
        raise typer.BadParameter("Choose erp, shop or bird.")

    if db:
        cases = [c for c in cases if c.db == db]
    if case_id:
        cases = [c for c in cases if c.id in set(case_id)]
    if sample:
        cases = datasets.sample(cases, sample)
    if not cases:
        raise typer.BadParameter("No cases match.")
    needed = {c.db: databases[c.db] for c in cases}

    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    out = out or RESULTS / f"{dataset}-{stamp}.jsonl"
    with _metastore() as metastore:
        config = ConfigService(metastore)
        settings = config.current()
        typer.echo(f"Model: {settings.llm_provider}:{settings.llm_model}")
        typer.echo(f"Syncing {len(needed)} source(s)...")
        sources = prepare_sources(metastore, config, needed, resync=resync)
        finished = run_cases(
            metastore,
            config,
            cases,
            needed,
            sources,
            out,
            workers=workers,
            with_evidence=evidence,
        )
    report = write_report(out, f"{dataset} eval, {settings.llm_model}")
    typer.echo(f"Results: {out}\nReport: {report}")
    if not finished:
        typer.echo("Not finished: run the same command later to resume.")
        raise typer.Exit(2)


@app.command(help="Write the Markdown report for a results file.")
def report(results: Path) -> None:
    typer.echo(write_report(results))


if __name__ == "__main__":
    app()
