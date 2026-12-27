import logging

from datalyst import telemetry
from datalyst.agent.state import AgentState, ErrorKind
from datalyst.catalog.query_tables import (
    catalog_problems,
    complete_table_names,
    repeated_rows,
)
from datalyst.core.exceptions import (
    NoConnectionError,
    QueryExecutionError,
    UnsafeQueryError,
    brief,
)
from datalyst.core.interfaces import DataSource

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
        if self._can_recheck(state) and (repeated := repeated_rows(query, *known)):
            logger.info("The query may count rows several times: %s", repeated)
            return {**_failure(ErrorKind.REPEATED_ROWS, repeated), "rechecked": True}
        return {"query": query}

    def _can_recheck(self, state: AgentState) -> bool:
        return not state.get("rechecked") and state["attempts"] < self._max_attempts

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
