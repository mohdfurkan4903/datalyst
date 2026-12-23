import json
import logging
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Annotated, Any, Protocol

import anyio
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field
from starlette.types import ASGIApp, Receive, Scope, Send

from datalyst import __version__, telemetry
from datalyst.api.errors import public_message
from datalyst.core.exceptions import (
    AuthenticationError,
    DatalystError,
    MetastoreError,
)
from datalyst.core.models import (
    AnalysisResult,
    DataSourceInfo,
    LLMDataPolicy,
    QueryResult,
    SourceChoice,
    SourceSuggestion,
    Table,
)
from datalyst.core.names import visible
from datalyst.mcp_server import MCP_PATH
from datalyst.mcp_server.address import METADATA_PATH, public_origin
from datalyst.metastore import Metastore
from datalyst.security import Principal
from datalyst.services import (
    AuthService,
    ConfigService,
    OAuthService,
    QuestionService,
)
from datalyst.services.oauth import SCOPE, is_app_token
from datalyst.services.questions import answer_status

logger = logging.getLogger(__name__)

PRINCIPAL_KEY = "datalyst_principal"
UNEXPECTED = (
    "Something went wrong in Datalyst. Try again, or ask an admin to check its logs."
)
TURNED_OFF = (
    "The Datalyst MCP server is turned off. An admin can turn it on under "
    "Settings → Advanced → AI tools."
)
MAX_DESCRIBE_TABLES = 100

INSTRUCTIONS = """\
Datalyst answers questions about the user's databases and uploaded files with \
read-only SQL, using only the data sources this user may access.

1. Call list_sources to see the data sources (use a source's name or id below).
2. Call ask with a plain-English question: Datalyst finds the tables, writes and \
checks the SQL, runs it and returns the rows. Leave source out if you don't know \
which one holds the data: Datalyst works it out. If it isn't sure, the status is \
"choose_source" and nothing was run: ask the user which source they mean, then call \
ask again with it. Pass the conversation_id of an answer to ask a follow-up ("and by \
month?"). When the user says how to answer \
(which table or column to use, a formula, what to leave out), pass it on in their \
exact words; it holds for later questions with the same conversation_id.
3. Use describe_source to read tables and columns, and run_sql to run your own \
read-only SQL when you know exactly what to query. A source of kind "mongodb" \
takes a MongoDB shell query instead: db.orders.aggregate([...]).

Results are capped; when "truncated" is true, ask for an aggregate or a filter \
instead of all rows. Every call is traced in Datalyst (see trace_id)."""


class Backend(Protocol):
    """What the MCP tools use from the application (AppServices fits)."""

    metastore: Metastore
    config: ConfigService
    auth: AuthService
    questions: QuestionService
    oauth: OAuthService


PrincipalResolver = Callable[[Context], Principal]


@dataclass
class _Tools:
    backend: Callable[[], Backend]
    principal: PrincipalResolver

    def list_sources(self, principal: Principal) -> dict[str, Any]:
        sources = _usable(self.backend(), principal)
        return {
            "sources": [_source_summary(s) for s in sources],
            "hint": "Pass a source's name or id to ask, describe_source or run_sql."
            if sources
            else "You cannot use any data source yet; ask a Datalyst admin for access.",
        }

    def describe_source(
        self,
        principal: Principal,
        source: str | None,
        search: str | None,
        offset: int,
        limit: int,
    ) -> dict[str, Any]:
        backend = self.backend()
        info = _resolve_source(backend, principal, source)
        tables = backend.questions.schema(principal, info.id).tables
        if search and search.strip():
            needle = search.strip().lower()
            tables = [t for t in tables if _mentions(t, needle)]
        page = tables[offset : offset + limit]
        samples = info.llm_data_policy != LLMDataPolicy.NAMES
        return {
            "source": _source_summary(info),
            "total_tables": len(tables),
            "returned": len(page),
            "next_offset": offset + limit if offset + limit < len(tables) else None,
            "tables": [_table(t, samples) for t in page],
            **(
                {"note": "No tables yet: Datalyst is still reading this source."}
                if not tables and not search
                else {}
            ),
        }

    def ask(
        self,
        principal: Principal,
        question: str,
        source: str | None,
        conversation_id: int | None,
        max_rows: int | None,
    ) -> dict[str, Any]:
        backend = self.backend()
        question = question.strip()
        if not visible(question):
            raise ToolError("The question is empty.")
        if (source or "").strip():
            info = _resolve_source(backend, principal, source)
            source_id = info.id
        else:
            _require_usable(_usable(backend, principal))
            source_id = None
        asked = backend.questions.ask_anywhere(
            principal, question, source_id, conversation_id
        )
        if isinstance(asked, SourceSuggestion):
            return _suggestion(asked)
        result = asked.answer
        status = answer_status(result)
        if status == "error":
            raise ToolError(_failure(result) + _same_chat(result.conversation_id))
        limit = _row_limit(backend, max_rows)
        answer: dict[str, Any] = {
            "status": status,
            "source": asked.source.name,
            "question": result.question,
            "interpreted_as": result.rewritten_question,
            "sql": result.query,
            "tables": result.tables,
            "conversation_id": result.conversation_id,
            "history_id": result.id,
            "trace_id": result.trace_id,
        }
        if result.memory_notes:
            answer["remembered"] = result.memory_notes
        if status == "noted":
            answer["noted"] = (
                "This instruction applies to later questions of this chat. Pass the "
                "same conversation_id when you ask them."
            )
        if status == "declined":
            answer["declined"] = (result.error or "").removeprefix("Declined:").strip()
        if result.result is not None:
            answer.update(_rows(result.result, limit))
        return answer

    def run_sql(
        self,
        principal: Principal,
        sql: str,
        source: str | None,
        max_rows: int | None,
    ) -> dict[str, Any]:
        backend = self.backend()
        if not sql.strip():
            raise ToolError("The SQL is empty.")
        info = _resolve_source(backend, principal, source)
        result = backend.questions.run_sql(principal, info.id, sql)
        return {
            "source": info.name,
            **_rows(result, _row_limit(backend, max_rows)),
            "trace_id": result.trace_id,
        }


def build_mcp_server(
    backend: Callable[[], Backend], principal: PrincipalResolver
) -> MCPServer:
    """The MCP server. ``backend`` gives the application's services, and
    ``principal`` tells which user a call acts for (and refuses it if none)."""
    tools = _Tools(backend, principal)
    server = MCPServer(
        "Datalyst",
        title="Datalyst",
        description="Ask questions about your data in plain English.",
        instructions=INSTRUCTIONS,
        version=__version__,
        warn_on_duplicate_tools=True,
    )
    read_only = ToolAnnotations(
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    )

    @server.tool(
        title="List data sources",
        description="The data sources (databases and uploaded files) you can ask about.",
        annotations=read_only,
    )
    async def list_sources(ctx: Context) -> dict[str, Any]:
        return await _run(tools, ctx, tools.list_sources)

    @server.tool(
        title="Describe a data source",
        description=(
            "Tables and columns of a data source, with their descriptions. Use "
            "search to find tables by name, column or meaning in big databases."
        ),
        annotations=read_only,
    )
    async def describe_source(
        ctx: Context,
        source: Annotated[
            str | None,
            Field(
                description="Name or id from list_sources; optional if you have one.",
                max_length=200,
            ),
        ] = None,
        search: Annotated[
            str | None,
            Field(description="Only tables mentioning this text.", max_length=200),
        ] = None,
        offset: Annotated[int, Field(ge=0, description="Tables to skip.")] = 0,
        limit: Annotated[
            int, Field(ge=1, le=MAX_DESCRIBE_TABLES, description="Tables to return.")
        ] = 30,
    ) -> dict[str, Any]:
        return await _run(
            tools, ctx, tools.describe_source, source, search, offset, limit
        )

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
        ctx: Context,
        question: Annotated[
            str,
            Field(min_length=1, max_length=2000, description="The question."),
        ],
        source: Annotated[
            str | None,
            Field(
                description="Name or id from list_sources; leave it out if "
                "you don't know which one holds the data.",
                max_length=200,
            ),
        ] = None,
        conversation_id: Annotated[
            int | None,
            Field(ge=1, description="Continue this earlier conversation."),
        ] = None,
        max_rows: Annotated[
            int | None,
            Field(ge=1, le=10_000, description="Most rows to return."),
        ] = None,
    ) -> dict[str, Any]:
        return await _run(
            tools, ctx, tools.ask, question, source, conversation_id, max_rows
        )

    @server.tool(
        title="Run SQL",
        description=(
            "Run one read-only SELECT on a data source (on MongoDB, one "
            "db.collection.aggregate([...]) or find(...)). Writes and unsafe "
            "statements are refused. Prefer ask unless you know the exact tables "
            "and columns (see describe_source)."
        ),
        annotations=read_only,
    )
    async def run_sql(
        ctx: Context,
        sql: Annotated[
            str,
            Field(
                min_length=1,
                max_length=20_000,
                description="One SELECT (or MongoDB) query.",
            ),
        ],
        source: Annotated[
            str | None,
            Field(
                description="Name or id from list_sources; optional if you have one.",
                max_length=200,
            ),
        ] = None,
        max_rows: Annotated[
            int | None,
            Field(ge=1, le=10_000, description="Most rows to return."),
        ] = None,
    ) -> dict[str, Any]:
        return await _run(tools, ctx, tools.run_sql, sql, source, max_rows)

    return server


async def _run[T](
    tools: _Tools, ctx: Context, action: Callable[..., T], *args: Any
) -> T:
    """Run a tool for the calling user in a worker thread (the services block),
    traced as coming over MCP, with Datalyst's errors told the way the REST API
    tells them: reasons for the caller's mistakes, fixed text for server faults."""
    request = _request(ctx)
    request_id = getattr(getattr(request, "state", None), "request_id", None)

    def call() -> T:
        channel = telemetry.channel.set(telemetry.CHANNEL_MCP)
        request_token = telemetry.request_id.set(request_id)
        try:
            backend = tools.backend()
            if not backend.config.current().mcp_enabled:
                raise ToolError(TURNED_OFF)
            principal = tools.principal(ctx)
            return action(principal, *args)
        finally:
            telemetry.request_id.reset(request_token)
            telemetry.channel.reset(channel)

    try:
        return await anyio.to_thread.run_sync(call)
    except ToolError:
        raise
    except DatalystError as e:
        raise ToolError(public_message(e) + _same_chat(e.conversation_id)) from e
    except Exception as e:
        logger.exception("MCP tool call failed")
        raise ToolError(UNEXPECTED) from e


def _same_chat(conversation_id: int | None) -> str:
    """A failed question is part of a chat too: without its number, the next one
    would start another."""
    if conversation_id is None:
        return ""
    return f" To continue this conversation, pass conversation_id {conversation_id}."


def _request(ctx: Context) -> Any:
    try:
        return ctx.request_context.request
    except (ValueError, AttributeError):
        return None


def request_principal(ctx: Context) -> Principal:
    """The user the HTTP endpoint authenticated for this request."""
    request = _request(ctx)
    principal = request.scope.get("state", {}).get(PRINCIPAL_KEY) if request else None
    if principal is None:
        raise AuthenticationError("Missing access token.")
    return principal


def _usable(backend: Backend, principal: Principal) -> list[DataSourceInfo]:
    return [s for s in backend.metastore.sources.all() if principal.can_use(s.id)]


def _require_usable(usable: list[DataSourceInfo]) -> None:
    if not usable:
        raise ToolError(
            "You cannot use any data source yet; ask a Datalyst admin for access."
        )


def _suggestion(asked: SourceSuggestion) -> dict[str, Any]:
    def shown(choice: SourceChoice) -> dict[str, Any]:
        return {"id": choice.id, "name": choice.name}

    best = asked.source
    return {
        "status": "choose_source",
        "question": asked.question,
        "recommended": shown(best) if best else None,
        "alternatives": [shown(choice) for choice in asked.alternatives],
        "next": (
            f'Nothing was run. "{best.name}" looks like the right data source, but it '
            "isn't certain. Ask the user to confirm it or pick another"
            if best
            else "Nothing was run: no data source clearly holds this. Ask the user "
            "which one they mean (list_sources shows them all)"
        )
        + ", then call ask again with the same question and that source.",
    }


def _resolve_source(
    backend: Backend, principal: Principal, reference: str | None
) -> DataSourceInfo:
    """A source the user may use, by id or name (any case). Sources the user
    cannot use are reported exactly like ones that do not exist."""
    usable = _usable(backend, principal)
    _require_usable(usable)
    reference = (reference or "").strip()
    if not reference:
        if len(usable) == 1:
            return usable[0]
        raise ToolError(
            "Say which data source to use: " + _names(usable) + ". Call "
            "list_sources for details."
        )
    if reference.isdigit():
        found = [s for s in usable if s.id == int(reference)]
        if found:
            return found[0]
    # A model may write the same letters another way.
    reference = unicodedata.normalize("NFKC", reference)
    exact = [s for s in usable if s.name == reference]
    if exact:
        return exact[0]
    folded = [s for s in usable if s.name.casefold() == reference.casefold()]
    if len(folded) == 1:
        return folded[0]
    if len(folded) > 1:
        raise ToolError(
            f'Several data sources are called "{reference}" in different case: '
            + _names(folded)
            + ". Use the exact name or the id."
        )
    raise ToolError(
        f'No data source "{reference}" that you can use. Available: '
        + _names(usable)
        + "."
    )


def _names(sources: list[DataSourceInfo], shown: int = 20) -> str:
    names = [f"{s.name} (id {s.id})" for s in sources[:shown]]
    if len(sources) > shown:
        names.append(f"and {len(sources) - shown} more")
    return ", ".join(names)


def _source_summary(source: DataSourceInfo) -> dict[str, Any]:
    return {
        "id": source.id,
        "name": source.name,
        "kind": source.kind,
        "status": source.status.value,
        **({"problem": source.status_detail} if source.status_detail else {}),
        "last_synced_at": source.last_synced_at.isoformat()
        if source.last_synced_at
        else None,
    }


def _mentions(table: Table, needle: str) -> bool:
    texts = [table.qualified_name, table.description or "", *table.synonyms]
    for column in table.columns:
        texts += [column.name, column.description or "", *column.synonyms]
    return any(needle in text.lower() for text in texts)


def _table(table: Table, samples: bool) -> dict[str, Any]:
    references = {fk.column: fk for fk in table.foreign_keys}
    columns = []
    for column in table.columns:
        item: dict[str, Any] = {"name": column.name, "type": column.data_type}
        if column.name in table.primary_key:
            item["primary_key"] = True
        if fk := references.get(column.name):
            item["references"] = f"{fk.references_table}.{fk.references_column}"
        if column.description:
            item["description"] = column.description
        if samples and column.sample_values:
            item["example_values"] = column.sample_values[:10]
        columns.append(item)
    described: dict[str, Any] = {
        "name": table.qualified_name,
        "kind": table.kind.value,
        "columns": columns,
    }
    if table.description:
        described["description"] = table.description
    if table.row_estimate is not None:
        described["row_estimate"] = table.row_estimate
    return described


def _row_limit(backend: Backend, asked: int | None) -> int:
    cap = backend.config.current().mcp_max_rows
    return min(asked, cap) if asked else cap


def _rows(result: QueryResult, limit: int) -> dict[str, Any]:
    data = result.model_dump(mode="json")
    rows = data["rows"][:limit]
    return {
        "columns": result.columns,
        "rows": rows,
        "row_count": result.row_count,
        "rows_returned": len(rows),
        "truncated": result.truncated or len(rows) < len(data["rows"]),
    }


def _failure(result: AnalysisResult) -> str:
    parts = [f"Datalyst could not answer: {result.error or 'unknown error'}"]
    if result.query:
        parts.append(f"Last SQL tried: {result.query}")
    if result.trace_id:
        parts.append(f"Trace id: {result.trace_id}")
    return "\n".join(parts)


class AuthenticatedMcpApp:
    """The MCP endpoint over HTTP: checks the access token on every request
    (so a revoked token or a changed role takes effect at once), then hands
    the request to the MCP transport with the user attached."""

    def __init__(self, transport: ASGIApp, backend: Callable[[], Backend]) -> None:
        self._transport = transport
        self._backend = backend

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._transport(scope, receive, send)
            return
        try:
            principal = await anyio.to_thread.run_sync(
                partial(self._authenticate, _bearer(scope))
            )
        except _Refused as refused:
            challenge = None
            if refused.status == 401:
                challenge = await anyio.to_thread.run_sync(
                    self._challenge, scope, refused
                )
            await _error(send, refused.status, refused.message, challenge)
            return
        scope.setdefault("state", {})[PRINCIPAL_KEY] = principal
        await self._transport(scope, receive, send)

    def _challenge(self, scope: Scope, refused: "_Refused") -> str:
        """How to sign in: apps that support OAuth start from here (RFC 9728)."""
        challenge = 'Bearer realm="datalyst"'
        backend = self._backend()
        if backend.oauth.enabled:
            origin = public_origin(scope, backend.config.current().mcp_public_url)
            challenge += (
                f', resource_metadata="{origin}{METADATA_PATH}{MCP_PATH}"'
                f', scope="{SCOPE}"'
            )
        if refused.token_sent:
            challenge += ', error="invalid_token"'
        return challenge

    def _authenticate(self, token: str | None) -> Principal:
        try:
            backend = self._backend()
            if not backend.config.current().mcp_enabled:
                raise _Refused(404, TURNED_OFF)
            if not token:
                raise _Refused(
                    401,
                    "Send a Datalyst access token as 'Authorization: Bearer <token>'. "
                    "Create one in Datalyst under Connect AI tools.",
                )
            if is_app_token(token):
                return backend.oauth.authenticate(token)
            return backend.auth.authenticate_access_token(token)
        except AuthenticationError as e:
            raise _Refused(401, str(e), token_sent=True) from e
        except MetastoreError as e:
            logger.exception("MCP sign-in failed")
            raise _Refused(503, public_message(e)) from e


class _Refused(Exception):
    def __init__(self, status: int, message: str, token_sent: bool = False) -> None:
        super().__init__(message)
        self.token_sent = token_sent
        self.status = status
        self.message = message


def _bearer(scope: Scope) -> str | None:
    for name, value in scope.get("headers", []):
        if name == b"authorization":
            scheme, _, credentials = value.decode("latin-1").partition(" ")
            if scheme.lower() == "bearer" and credentials.strip():
                return credentials.strip()
            return None
    return None


async def _error(
    send: Send, status: int, message: str, challenge: str | None = None
) -> None:
    body = json.dumps(
        {
            "error": {
                "type": "Unauthorized" if status == 401 else "Error",
                "message": message,
            }
        }
    ).encode()
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode()),
    ]
    if challenge:
        headers.append((b"www-authenticate", challenge.encode("latin-1")))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


def mount(app: Any, backend: Callable[[], Backend]) -> MCPServer:
    """Serve MCP at ``MCP_PATH`` on a Starlette/FastAPI app. The returned
    server's session manager must run for the app's lifetime."""
    from mcp.server.transport_security import TransportSecuritySettings
    from starlette.routing import Route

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
    from mcp.server.streamable_http_manager import StreamableHTTPASGIApp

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
