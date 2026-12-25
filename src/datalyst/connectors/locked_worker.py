"""Answers questions about one uploaded or fetched source, in a process of its own
(core/isolated.py). It ends when nobody is left to ask.

    python -m datalyst.connectors.locked_worker   (lines of JSON on stdin and stdout)
"""

import json
import sys
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any

from datalyst.connectors.values import pack
from datalyst.core import isolated
from datalyst.core.exceptions import QueryExecutionError
from datalyst.core.models import ColumnRef, QueryResult, TableRef


def main() -> None:
    questions, answers = sys.stdin, sys.stdout
    sys.stdout = sys.stderr  # nothing a library prints may end up in an answer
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
        answers.write(json.dumps(answer) + "\n")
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


if __name__ == "__main__":
    main()
