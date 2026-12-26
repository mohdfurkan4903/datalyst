"""Answers questions about one uploaded or fetched source, in a process of its own
(core/isolated.py). It ends when nobody is left to ask.

A question is a line of JSON on stdin, and so is its answer."""

import json
import sys
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import IO, Any

from datalyst.connectors.values import pack
from datalyst.core import isolated
from datalyst.core.exceptions import QueryExecutionError
from datalyst.core.models import ColumnRef, QueryResult, TableRef


def main(_: list[str], answers: IO[bytes]) -> None:
    questions = sys.stdin
    setup = json.loads(questions.readline())
    isolated.limit(setup["memory"], read=setup["read"], write=setup["write"])
    source = _open(setup["kind"], setup["options"])
    for line in questions:
        question = json.loads(line)
        try:
            answer = {"answer": _TASKS[question["task"]](source, question)}
        except QueryExecutionError as e:
            answer = {"refused": str(e)}
        except Exception as e:  # noqa: BLE001 - it goes on answering
            where = traceback.extract_tb(e.__traceback__)[-1]
            place = f"{type(e).__name__} at {Path(where.filename).name}:{where.lineno}"
            answer = {"failed": place}
        answers.write(json.dumps(answer).encode() + b"\n")
        answers.flush()


def _open(kind: str, options: dict) -> Any:
    if kind == "sqlite":
        from datalyst.connectors.sqlite.connector import SQLiteDataSource

        return SQLiteDataSource(Path(options.pop("path")), **options)
    from datalyst.connectors.files.connector import FilesDataSource

    return FilesDataSource(
        options.pop("url"), Path(options.pop("files_dir")), **options
    )


def _result(result: QueryResult) -> dict:
    rows = [[pack(value) for value in row] for row in result.rows]
    return result.model_dump(exclude={"rows"}) | {"rows": rows}


def _models(models: list) -> list[dict]:
    return [model.model_dump(mode="json") for model in models]


def _tables(question: dict) -> list[TableRef] | None:
    tables = question["tables"]
    return None if tables is None else [TableRef(**table) for table in tables]


_TASKS: dict[str, Callable[[Any, dict], Any]] = {
    "check": lambda source, question: source.check(),
    "inspect": lambda source, question: source.inspect(),
    "execute": lambda source, question: _result(source.execute(question["query"])),
    "fingerprints": lambda source, question: _models(source.fingerprints()),
    "describe_tables": lambda source, question: _models(
        source.describe_tables(_tables(question))
    ),
    "sample_rows": lambda source, question: _result(
        source.sample_rows(TableRef(**question["table"]), question["limit"])
    ),
    "top_values": lambda source, question: _models(
        source.top_values(
            ColumnRef(**question["column"]), question["limit"], question["scan_rows"]
        )
    ),
    "containment": lambda source, question: source.containment(
        ColumnRef(**question["child"]),
        ColumnRef(**question["parent"]),
        question["sample_size"],
    ).model_dump(),
}
