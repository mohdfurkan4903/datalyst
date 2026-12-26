from typing import Annotated, Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from datalyst.core.models import SourceSuggestion
from datalyst.core.names import visible
from datalyst.mcp_server.answer_description import (
    describe_answer,
    describe_failure,
    describe_suggestion,
)
from datalyst.mcp_server.backend import Backend
from datalyst.mcp_server.result_rows import row_limit
from datalyst.mcp_server.source_access import find_source, require_usable_sources
from datalyst.mcp_server.tool_caller import ToolCaller, how_to_continue
from datalyst.mcp_server.tools.options import LONGEST_SOURCE_NAME, MaxRowsOption
from datalyst.security import Principal
from datalyst.services.questions import answer_status


def add_ask(server: MCPServer, caller: ToolCaller) -> None:
    @server.tool(
        title="Ask a question",
        description=(
            "Ask a question about the user's data in plain English. Datalyst picks "
            "the data source (unless you name one) and the tables, writes read-only "
            "SQL, checks and runs it, and returns the SQL with the result rows. If "
            "it isn't sure which source to use, it runs nothing and says which to "
            "offer the user. Pass conversation_id from an earlier answer to ask a "
            "follow-up."
        ),
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=False,
        ),
    )
    async def ask(
        context: Context,
        question: Annotated[
            str, Field(min_length=1, max_length=2000, description="The question.")
        ],
        source: Annotated[
            str | None,
            Field(
                description="Name or id from list_sources; leave it out if "
                "you don't know which one holds the data.",
                max_length=LONGEST_SOURCE_NAME,
            ),
        ] = None,
        conversation_id: Annotated[
            int | None, Field(ge=1, description="Continue this earlier conversation.")
        ] = None,
        max_rows: MaxRowsOption = None,
    ) -> dict[str, Any]:
        return await caller.run(
            context,
            "ask",
            _answer_question,
            question,
            source,
            conversation_id,
            max_rows,
        )


def _answer_question(
    backend: Backend,
    principal: Principal,
    question: str,
    source_name_or_id: str | None,
    conversation_id: int | None,
    max_rows: int | None,
) -> dict[str, Any]:
    question = question.strip()
    if not visible(question):
        raise ToolError("The question is empty.")
    source_id = _chosen_source_id(backend, principal, source_name_or_id)
    asked = backend.questions.ask_anywhere(
        principal, question, source_id, conversation_id
    )
    if isinstance(asked, SourceSuggestion):
        return describe_suggestion(asked)
    answer = asked.answer
    if answer_status(answer) == "error":
        raise ToolError(
            describe_failure(answer) + how_to_continue(answer.conversation_id)
        )
    return describe_answer(asked, row_limit(backend, max_rows))


def _chosen_source_id(
    backend: Backend, principal: Principal, name_or_id: str | None
) -> int | None:
    """None when the caller leaves the choice to Datalyst."""
    if (name_or_id or "").strip():
        return find_source(backend, principal, name_or_id).id
    require_usable_sources(backend, principal)
    return None
