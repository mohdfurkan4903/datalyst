import logging

from datalyst import telemetry
from datalyst.agent.state import AgentState, ErrorKind, asked_for
from datalyst.catalog.query_tables import (
    catalog_problems,
    complete_table_names,
    dropped_values,
    filter_from_note,
    missing_neighbours,
    repeated_rows,
    split_groups,
    wrong_level,
)
from datalyst.core.exceptions import (
    NoConnectionError,
    QueryExecutionError,
    UnsafeQueryError,
    brief,
)
from datalyst.core.interfaces import DataSource
from datalyst.core.models import DataSchema

logger = logging.getLogger(__name__)

NO_QUERY = "The AI model gave no query for this question. Ask it in other words."


class QueryRunner:
    """Checks the model's query and runs it."""

    def __init__(self, datasource: DataSource, max_attempts: int) -> None:
        self._datasource = datasource
        self._max_attempts = max_attempts

    def validate(self, state: AgentState) -> AgentState:
        query = (state.get("query") or "").strip()
        if not query:
            logger.warning("The AI model answered without a query")
            return _failure(ErrorKind.UNSAFE, NO_QUERY)
        try:
            query = self._datasource.validate(query)
        except UnsafeQueryError as e:
            logger.warning("The AI model's query was refused: %s", brief(e))
            return _failure(ErrorKind.UNSAFE, str(e))
        known = (
            state["catalog"],
            self._datasource.sql_dialect,
            self._datasource.default_schema,
        )
        query = complete_table_names(query, *known)
        problems = catalog_problems(query, *known)
        if problems:
            return _failure(ErrorKind.SCHEMA, " ".join(problems))
        return self._recheck(query, state, known) or {"query": query}

    def _recheck(
        self, query: str, state: AgentState, known: tuple[DataSchema, str, str]
    ) -> AgentState | None:
        """What the model should think over, once each: the query would run, but its
        numbers may be wrong."""
        if state["attempts"] >= self._max_attempts:
            return None
        rechecked = state.get("rechecked") or []
        checks = {
            ErrorKind.FILTER_FROM_NOTE: lambda: filter_from_note(
                query, asked_for(state), *known
            ),
            ErrorKind.REPEATED_ROWS: lambda: repeated_rows(query, *known),
            ErrorKind.SPLIT_GROUPS: lambda: split_groups(query, *known),
            ErrorKind.DROPPED_VALUES: lambda: dropped_values(query, known[1]),
            ErrorKind.WRONG_LEVEL: lambda: wrong_level(
                query, state["question"], *known
            ),
            ErrorKind.MISSING_NEIGHBOURS: lambda: missing_neighbours(query, *known),
        }
        for kind, find_problem in checks.items():
            if kind not in rechecked and (problem := find_problem()):
                logger.info("Asking the AI model to think over its query: %s", kind)
                return {**_failure(kind, problem), "rechecked": [*rechecked, kind]}
        return None

    def execute(self, state: AgentState) -> AgentState:
        query = state["query"]
        with telemetry.query_span(self._datasource.sql_dialect, query) as span:
            try:
                result = self._datasource.execute(query)
            except NoConnectionError as e:
                telemetry.fail(span, e.reason)
                logger.warning("No connection to the database: %s", e.reason)
                return _failure(ErrorKind.UNREACHABLE, str(e))
            except QueryExecutionError as e:
                telemetry.fail(span, str(e))
                return _failure(ErrorKind.EXECUTION, str(e))
            telemetry.set_attributes(
                span, **{"db.response.returned_rows": result.row_count}
            )
        return {"result": result}


def _failure(kind: ErrorKind, error: str) -> AgentState:
    return {"error": error, "error_kind": kind}
