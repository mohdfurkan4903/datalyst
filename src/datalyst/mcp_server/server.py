from functools import partial
from typing import Any

import anyio
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.streamable_http_manager import StreamableHTTPASGIApp
from mcp.server.transport_security import TransportSecuritySettings
from starlette.routing import Route

import datalyst
from datalyst.core.addresses import MCP_PATH
from datalyst.mcp_server.backend import Backend, BackendProvider
from datalyst.mcp_server.http_endpoint import AuthenticatedMcpApp, request_principal
from datalyst.mcp_server.instructions import INSTRUCTIONS
from datalyst.mcp_server.tool_caller import PrincipalResolver, ToolCaller
from datalyst.mcp_server.tools.ask import add_ask
from datalyst.mcp_server.tools.describe_source import add_describe_source
from datalyst.mcp_server.tools.list_sources import add_list_sources
from datalyst.mcp_server.tools.run_sql import add_run_sql
from datalyst.security import Principal


def build_mcp_server(
    backend: BackendProvider, principal: PrincipalResolver
) -> MCPServer:
    """The MCP server. ``backend`` gives the application's services, and
    ``principal`` tells which user a call acts for (and refuses it if none)."""
    server = MCPServer(
        "Datalyst",
        title="Datalyst",
        description="Ask questions about your data in plain English.",
        instructions=INSTRUCTIONS,
        version=datalyst.__version__,
        warn_on_duplicate_tools=True,
    )
    caller = ToolCaller(backend, principal)
    add_list_sources(server, caller)
    add_describe_source(server, caller)
    add_ask(server, caller)
    add_run_sql(server, caller)
    return server


def mount(app: Any, backend: BackendProvider) -> MCPServer:
    """Serve MCP at ``MCP_PATH`` on a Starlette/FastAPI app. The returned
    server's session manager must run for the app's lifetime."""
    server = build_mcp_server(backend, request_principal)
    # Stateless JSON responses: any API process can serve any call, nothing is
    # kept between calls. Host checks (against DNS rebinding) are not needed:
    # every request must carry a token, which browsers never send on their own.
    server.streamable_http_app(
        streamable_http_path=MCP_PATH,
        json_response=True,
        stateless_http=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=False
        ),
    )
    transport = StreamableHTTPASGIApp(server.session_manager)
    app.router.routes.append(
        Route(
            MCP_PATH,
            endpoint=AuthenticatedMcpApp(transport, backend),
            methods=["GET", "POST", "DELETE"],
        )
    )
    return server


async def serve_stdio(backend: Backend, secret: str) -> None:
    """Serve MCP over stdin/stdout for a local AI tool, acting for the user
    who owns ``secret``; checked again on every call."""

    def principal(_: Context) -> Principal:
        return backend.auth.authenticate_access_token(secret)

    await anyio.to_thread.run_sync(partial(principal, None))  # fail fast
    await build_mcp_server(lambda: backend, principal).run_stdio_async()
