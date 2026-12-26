from typing import Annotated, Any

from mcp.server.mcpserver import Context, MCPServer
from pydantic import Field

from datalyst.core.models import LLMDataPolicy
from datalyst.mcp_server.backend import Backend
from datalyst.mcp_server.source_access import find_source
from datalyst.mcp_server.source_description import describe_source_state
from datalyst.mcp_server.table_description import describe_table, mentions
from datalyst.mcp_server.tool_caller import ToolCaller
from datalyst.mcp_server.tools.options import SAFE_TO_REPEAT, SourceOption
from datalyst.security import Principal

MOST_TABLES_PER_CALL = 100


def add_describe_source(server: MCPServer, caller: ToolCaller) -> None:
    @server.tool(
        title="Describe a data source",
        description=(
            "Tables and columns of a data source, with their descriptions. Use "
            "search to find tables by name, column or meaning in big databases."
        ),
        annotations=SAFE_TO_REPEAT,
    )
    async def describe_source(
        context: Context,
        source: SourceOption = None,
        search: Annotated[
            str | None,
            Field(description="Only tables mentioning this text.", max_length=200),
        ] = None,
        offset: Annotated[int, Field(ge=0, description="Tables to skip.")] = 0,
        limit: Annotated[
            int, Field(ge=1, le=MOST_TABLES_PER_CALL, description="Tables to return.")
        ] = 30,
    ) -> dict[str, Any]:
        return await caller.run(
            context, "describe_source", _tables_of_source, source, search, offset, limit
        )


def _tables_of_source(
    backend: Backend,
    principal: Principal,
    source_name_or_id: str | None,
    search: str | None,
    offset: int,
    limit: int,
) -> dict[str, Any]:
    source = find_source(backend, principal, source_name_or_id)
    tables = backend.questions.schema(principal, source.id).tables
    if search and search.strip():
        words = search.lower().split()
        tables = [table for table in tables if mentions(table, words)]
    end = offset + limit
    page = tables[offset:end]
    with_example_values = source.llm_data_policy != LLMDataPolicy.NAMES
    described: dict[str, Any] = {
        "source": describe_source_state(source),
        "total_tables": len(tables),
        "returned": len(page),
        "next_offset": end if end < len(tables) else None,
        "tables": [describe_table(table, with_example_values) for table in page],
    }
    if not tables and not search:
        described["note"] = "No tables yet: Datalyst is still reading this source."
    return described
