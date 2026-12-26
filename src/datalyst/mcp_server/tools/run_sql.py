from typing import Annotated, Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from datalyst.mcp_server.backend import Backend
from datalyst.mcp_server.result_rows import describe_rows, row_limit
from datalyst.mcp_server.source_access import find_source
from datalyst.mcp_server.tool_caller import ToolCaller
from datalyst.mcp_server.tools.options import (
    SAFE_TO_REPEAT,
    MaxRowsOption,
    SourceOption,
)
from datalyst.security import Principal


def add_run_sql(server: MCPServer, caller: ToolCaller) -> None:
    @server.tool(
        title="Run SQL",
        description=(
            "Run one read-only SELECT on a data source (on MongoDB, one "
            "db.collection.aggregate([...]) or find(...)). Writes and unsafe "
            "statements are refused. Prefer ask unless you know the exact tables "
            "and columns (see describe_source)."
        ),
        annotations=SAFE_TO_REPEAT,
    )
    async def run_sql(
        context: Context,
        sql: Annotated[
            str,
            Field(
                min_length=1,
                max_length=20_000,
                description="One SELECT (or MongoDB) query.",
            ),
        ],
        source: SourceOption = None,
        max_rows: MaxRowsOption = None,
    ) -> dict[str, Any]:
        return await caller.run(context, "run_sql", _run_query, sql, source, max_rows)


def _run_query(
    backend: Backend,
    principal: Principal,
    sql: str,
    source_name_or_id: str | None,
    max_rows: int | None,
) -> dict[str, Any]:
    if not sql.strip():
        raise ToolError("The SQL is empty.")
    source = find_source(backend, principal, source_name_or_id)
    # The question service refuses everything but read-only queries.
    result = backend.questions.run_sql(principal, source.id, sql)
    return {
        "source": source.name,
        **describe_rows(result, row_limit(backend, max_rows)),
        "trace_id": result.trace_id,
    }
