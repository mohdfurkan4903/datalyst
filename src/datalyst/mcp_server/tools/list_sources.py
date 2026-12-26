from typing import Any

from mcp.server.mcpserver import Context, MCPServer

from datalyst.mcp_server.backend import Backend
from datalyst.mcp_server.source_access import NO_USABLE_SOURCES, usable_sources
from datalyst.mcp_server.source_description import describe_source_state
from datalyst.mcp_server.tool_caller import ToolCaller
from datalyst.mcp_server.tools.options import SAFE_TO_REPEAT
from datalyst.security import Principal


def add_list_sources(server: MCPServer, caller: ToolCaller) -> None:
    @server.tool(
        title="List data sources",
        description="The data sources (databases and uploaded files) you can ask about.",
        annotations=SAFE_TO_REPEAT,
    )
    async def list_sources(context: Context) -> dict[str, Any]:
        return await caller.run(context, "list_sources", _sources_of_user)


def _sources_of_user(backend: Backend, principal: Principal) -> dict[str, Any]:
    sources = usable_sources(backend, principal)
    return {
        "sources": [describe_source_state(source) for source in sources],
        "hint": "Pass a source's name or id to ask, describe_source or run_sql."
        if sources
        else NO_USABLE_SOURCES,
    }
