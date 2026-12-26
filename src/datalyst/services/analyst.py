import time
from collections.abc import Sequence

from datalyst import telemetry
from datalyst.agent import AnalystAgent
from datalyst.agent.memory import MemoryUpdate
from datalyst.catalog import SchemaCatalog
from datalyst.catalog.query_tables import catalog_problems, complete_table_names
from datalyst.core.exceptions import ConfigurationError, UnsafeQueryError, brief
from datalyst.core.interfaces import DataSource
from datalyst.core.models import (
    AnalysisResult,
    DataSchema,
    Memory,
    QueryResult,
    Turn,
)


class AnalystService:
    """Answers questions about one data source and runs queries on it. ``agent`` is
    the reason there is none when no AI model is set up: queries still run."""

    def __init__(
        self,
        datasource: DataSource,
        catalog: SchemaCatalog,
        agent: AnalystAgent | ConfigurationError,
    ) -> None:
        self._datasource = datasource
        self._catalog = catalog
        self._agent = agent

    def require_agent(self) -> AnalystAgent:
        if isinstance(self._agent, ConfigurationError):
            raise ConfigurationError(str(self._agent))
        return self._agent

    @property
    def sql_dialect(self) -> str:
        return self._datasource.sql_dialect

    @property
    def default_schema(self) -> str:
        return self._datasource.default_schema

    def schema(self, refresh: bool = False) -> DataSchema:
        return self._catalog.get(refresh=refresh)

    def ask(
        self,
        question: str,
        turns: Sequence[Turn] = (),
        memories: Sequence[str] = (),
    ) -> AnalysisResult:
        started = time.perf_counter()
        state = self.require_agent().run(question, self._catalog.get(), turns, memories)
        error = state.get("error")
        return AnalysisResult(
            question=question,
            query=state.get("query"),
            result=state.get("result"),
            error=brief(error) if error else None,
            attempts=state.get("attempts", 0),
            tables=[] if state.get("noted") else state.get("tables", []),
            noted=state.get("noted", False),
            rewritten_question=state.get("rewritten_question"),
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
        )

    def extract_memory(self, question: str, existing: Sequence[Memory]) -> MemoryUpdate:
        return self.require_agent().extract_memory(question, existing)

    def run_sql(self, sql: str) -> QueryResult:
        known = (
            self._catalog.get(),
            self._datasource.sql_dialect,
            self._datasource.default_schema,
        )
        query = complete_table_names(self._datasource.validate(sql), *known)
        problems = catalog_problems(query, *known)
        if problems:
            raise UnsafeQueryError(" ".join(problems))
        with telemetry.query_span(self._datasource.sql_dialect, query) as span:
            result = self._datasource.execute(query)
            telemetry.set_attributes(
                span, **{"db.response.returned_rows": result.row_count}
            )
        return result

    def close(self) -> None:
        self._datasource.close()
