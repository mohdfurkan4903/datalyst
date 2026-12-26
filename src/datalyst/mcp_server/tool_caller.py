import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Concatenate

import anyio
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError

from datalyst import telemetry
from datalyst.core.exceptions import DatalystError, brief
from datalyst.mcp_server.backend import TURNED_OFF, Backend, BackendProvider
from datalyst.security import Principal
from datalyst.services.public_errors import public_message

logger = logging.getLogger(__name__)

UNEXPECTED = (
    "Something went wrong in Datalyst. Try again, or ask an admin to check its logs."
)

PrincipalResolver = Callable[[Context], Principal]


@dataclass
class ToolCaller:
    """Runs a tool for the user who calls it."""

    get_backend: BackendProvider
    get_principal: PrincipalResolver

    async def run[**P, T](
        self,
        context: Context,
        tool: str,
        action: Callable[Concatenate[Backend, Principal, P], T],
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> T:
        """Run ``action`` in a worker thread (the services block), traced as coming
        over MCP, with Datalyst's errors told the way the REST API tells them:
        reasons for the caller's mistakes, fixed text for server faults."""
        request = http_request(context)
        request_id = getattr(getattr(request, "state", None), "request_id", None)

        def call() -> T:
            channel_token = telemetry.channel.set(telemetry.CHANNEL_MCP)
            request_token = telemetry.request_id.set(request_id)
            try:
                backend = self.get_backend()
                if not backend.config.current().mcp_enabled:
                    raise ToolError(TURNED_OFF)
                principal = self.get_principal(context)
                logger.info("%s used the tool %s", principal.user.email, tool)
                return action(backend, principal, *args, **kwargs)
            finally:
                telemetry.request_id.reset(request_token)
                telemetry.channel.reset(channel_token)

        try:
            return await anyio.to_thread.run_sync(call)
        except ToolError:
            raise
        except DatalystError as error:
            logger.info("The tool %s was refused: %s", tool, brief(error))
            raise ToolError(
                public_message(error) + how_to_continue(error.conversation_id)
            ) from error
        except Exception as error:
            logger.exception("The tool %s failed", tool)
            raise ToolError(UNEXPECTED) from error


def http_request(context: Context) -> Any:
    """The HTTP request a call came in, or None over stdin/stdout."""
    try:
        return context.request_context.request
    except (ValueError, AttributeError):
        return None


def how_to_continue(conversation_id: int | None) -> str:
    """A failed question is part of a chat too: without its number, the next one
    would start another."""
    if conversation_id is None:
        return ""
    return f"\nTo continue this conversation, pass conversation_id {conversation_id}."
