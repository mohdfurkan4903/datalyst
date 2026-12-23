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


def _models(found: list) -> list[dict]:
    return [model.model_dump(mode="json") for model in found]


def _tables(question: dict) -> list[TableRef] | None:
    tables = question["tables"]
    return None if tables is None else [TableRef(**t) for t in tables]


_TASKS: dict[str, Callable[[Any, dict], Any]] = {
    "check": lambda s, q: s.check(),
    "inspect": lambda s, q: s.inspect(),
    "execute": lambda s, q: _result(s.execute(q["query"])),
    "fingerprints": lambda s, q: _models(s.fingerprints()),
    "describe_tables": lambda s, q: _models(s.describe_tables(_tables(q))),
    "sample_rows": lambda s, q: _result(
        s.sample_rows(TableRef(**q["table"]), q["limit"])
    ),
    "top_values": lambda s, q: _models(
        s.top_values(ColumnRef(**q["column"]), q["limit"], q["scan_rows"])
    ),
    "containment": lambda s, q: s.containment(
        ColumnRef(**q["child"]), ColumnRef(**q["parent"]), q["sample_size"]
    ).model_dump(),
}


if __name__ == "__main__":
    main()
