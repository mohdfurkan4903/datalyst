import logging

from datalyst import telemetry
from datalyst.agent.state import AgentState, ErrorKind
from datalyst.catalog.query_tables import catalog_problems, complete_table_names
from datalyst.core.exceptions import (
    DatabaseUnreachableError,
    QueryExecutionError,
    UnsafeQueryError,
)
from datalyst.core.interfaces import DataSource

logger = logging.getLogger(__name__)


class QueryRunner:
    """Checks the model's query and runs it."""

    def __init__(self, datasource: DataSource) -> None:
        self._datasource = datasource

    def validate(self, state: AgentState) -> AgentState:
        try:
            query = self._datasource.validate(state.get("query") or "")
        except UnsafeQueryError as e:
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
        return {"query": query}

    def execute(self, state: AgentState) -> AgentState:
        query = state["query"]
        with telemetry.query_span(self._datasource.sql_dialect, query) as span:
            try:
                result = self._datasource.execute(query)
            except DatabaseUnreachableError as e:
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
