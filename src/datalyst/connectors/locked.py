"""Sources that are files from outside: uploads, Google Sheets, S3 and SQLite. The
server never opens them itself. Every question goes to a process that can do nothing
but read them (core/isolated.py, locked_worker.py)."""

import logging
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from datalyst.connectors.values import unpack
from datalyst.core.exceptions import FilesMissingError, QueryExecutionError
from datalyst.core.interfaces import DataSource, QueryValidator
from datalyst.core.isolated import Helper, HelperEndedError
from datalyst.core.models import (
    ColumnRef,
    ColumnStats,
    Containment,
    DataSchema,
    QueryResult,
    Table,
    TableFingerprint,
    TableRef,
    ValueCount,
)

logger = logging.getLogger(__name__)

MODULE = "datalyst.connectors.locked_worker"
MOST_HELPERS = 8  # for one source; more questions wait for their turn
IDLE_SECONDS = 60
MARGIN_SECONDS = 20  # to start, and to wait for a file another program locked
UNREADABLE = "The file could not be read. It may be damaged or too large."


class LockedDataSource(DataSource):
    """Stands in for a source of type ``source_class``, which is made in the helpers."""

    def __init__(
        self,
        kind: str,
        source_class: type[DataSource],
        options: dict[str, Any],
        folder: Path,
        *,
        validator: QueryValidator,
        memory_bytes: int,
        timeout_seconds: float,
    ) -> None:
        for name in DataSource.__annotations__:
            setattr(self, name, getattr(source_class, name))
        self.folder = folder
        self._validator = validator
        self._timeout = timeout_seconds
        self._setup = {
            "kind": kind,
            "options": options | {"timeout_seconds": timeout_seconds},
            "memory": memory_bytes,
        }
        self._lock = threading.Lock()
        self._turns = threading.BoundedSemaphore(MOST_HELPERS)
        # When each was last used, what it may do, and the helper.
        self._idle: list[tuple[float, tuple, Helper]] = []
        self._sweeper: threading.Timer | None = None

    def validate(self, query: str) -> str:
        return self._validator.validate(query)

    def check(self) -> None:
        self._ask("check")

    def execute(self, query: str) -> QueryResult:
        self._need_folder()  # or the helper says that the table doesn't exist
        return _result(self._ask("execute", query=query))

    def get_schema(self) -> DataSchema:
        return DataSchema(tables=self.describe_tables())

    def fingerprints(self) -> list[TableFingerprint]:
        self._need_folder()  # or all tables would seem to be removed
        return [TableFingerprint(**answer) for answer in self._ask("fingerprints")]

    def describe_tables(self, tables: Sequence[TableRef] | None = None) -> list[Table]:
        self._need_folder()
        wanted = None if tables is None else [table.model_dump() for table in tables]
        answers = self._ask("describe_tables", tables=wanted)
        return [Table(**answer) for answer in answers]

    def column_stats(self, table: TableRef) -> list[ColumnStats]:
        return []  # neither kind keeps any

    def sample_rows(self, table: TableRef, limit: int = 100) -> QueryResult:
        return _result(self._ask("sample_rows", table=table.model_dump(), limit=limit))

    def top_values(
        self, column: ColumnRef, limit: int = 50, scan_rows: int = 10_000
    ) -> list[ValueCount]:
        answers = self._ask(
            "top_values", column=column.model_dump(), limit=limit, scan_rows=scan_rows
        )
        return [ValueCount(**answer) for answer in answers]

    def containment(
        self, child: ColumnRef, parent: ColumnRef, sample_size: int = 1000
    ) -> Containment:
        answer = self._ask(
            "containment",
            child=child.model_dump(),
            parent=parent.model_dump(),
            sample_size=sample_size,
        )
        return Containment(**answer)

    def close(self) -> None:
        with self._lock:
            idle, self._idle = self._idle, []
            if self._sweeper:
                self._sweeper.cancel()
                self._sweeper = None
        for *_, helper in idle:
            helper.end()

    def _need_folder(self) -> None:
        if not self.folder.is_dir():
            raise FilesMissingError(f"There is no folder {self.folder}")

    # --- Helpers ----------------------------------------------------------------------

    def _writes(self) -> bool:
        """Whether the folder has to be written to, only to read."""
        return False

    def _ask(self, task: str, **details: Any) -> Any:
        question = {"task": task, **details}
        with self._turns:
            allowed = self._allowed()
            helper = self._take_idle(allowed)
            try:
                answer = helper and helper.ask(question, self._timeout + MARGIN_SECONDS)
            except HelperEndedError as e:
                if e.late:
                    raise self._too_late() from e
                answer = None  # it may have ended long ago: ask a new one
            if answer is None:
                helper = self._start_helper(allowed)
                try:
                    answer = helper.ask(question, self._timeout + MARGIN_SECONDS)
                except HelperEndedError as e:
                    if e.late:
                        raise self._too_late() from e
                    logger.warning("A helper ended while it was asked to %s", task)
                    raise QueryExecutionError(UNREADABLE) from e
            self._put_back(allowed, helper)
        if "refused" in answer:
            raise QueryExecutionError(str(answer["refused"]))
        if "answer" not in answer:
            logger.warning("A helper failed to %s: %s", task, answer.get("failed"))
            raise QueryExecutionError(UNREADABLE)
        return answer["answer"]

    def _too_late(self) -> QueryExecutionError:
        return QueryExecutionError(
            f"The query ran longer than {self._timeout:g} seconds and was stopped."
        )

    def _allowed(self) -> tuple:
        """What a helper may use. One made for a folder can't use one that took its
        place."""
        try:
            stat = self.folder.stat()
        except OSError:
            return (None, False)
        return ((stat.st_dev, stat.st_ino), self._writes())

    def _start_helper(self, allowed: tuple) -> Helper:
        folder = [str(self.folder)]
        write = folder if allowed[1] else []
        return Helper(MODULE, self._setup | {"read": folder, "write": write})

    def _take_idle(self, allowed: tuple) -> Helper | None:
        with self._lock:
            for position in reversed(range(len(self._idle))):
                if self._idle[position][1] == allowed:
                    return self._idle.pop(position)[2]
        return None

    def _put_back(self, allowed: tuple, helper: Helper) -> None:
        with self._lock:
            self._idle.append((time.monotonic(), allowed, helper))
            if self._sweeper is None:
                self._sweep_later()

    def _sweep_later(self) -> None:
        self._sweeper = threading.Timer(IDLE_SECONDS / 2, self._sweep)
        self._sweeper.daemon = True
        self._sweeper.start()

    def _sweep(self) -> None:
        """Ends the helpers that were not used for a while."""
        oldest_kept = time.monotonic() - IDLE_SECONDS
        with self._lock:
            expired = [entry for entry in self._idle if entry[0] < oldest_kept]
            self._idle = [entry for entry in self._idle if entry[0] >= oldest_kept]
            self._sweeper = None
            if self._idle:
                self._sweep_later()
        for *_, helper in expired:
            helper.end()


def _result(answer: dict) -> QueryResult:
    rows = [[unpack(value) for value in row] for row in answer.pop("rows")]
    return QueryResult(**answer, rows=rows)
