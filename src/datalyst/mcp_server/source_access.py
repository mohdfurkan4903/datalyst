import unicodedata

from mcp.server.mcpserver.exceptions import ToolError

from datalyst.core.models import DataSourceInfo
from datalyst.mcp_server.backend import Backend
from datalyst.security import Principal

NO_USABLE_SOURCES = (
    "You cannot use any data source yet; ask a Datalyst admin for access."
)
NO_SOURCES = "There is no data source yet. Add one in Datalyst, on the Data page."
MOST_NAMES_LISTED = 20


def usable_sources(backend: Backend, principal: Principal) -> list[DataSourceInfo]:
    return [
        source
        for source in backend.metastore.sources.all()
        if principal.can_use(source.id)
    ]


def require_usable_sources(
    backend: Backend, principal: Principal
) -> list[DataSourceInfo]:
    usable = usable_sources(backend, principal)
    if not usable:
        raise ToolError(NO_SOURCES if principal.is_admin else NO_USABLE_SOURCES)
    return usable


def find_source(
    backend: Backend, principal: Principal, name_or_id: str | None
) -> DataSourceInfo:
    """A source the user may use, by id or name (any case). Sources the user
    cannot use are reported exactly like ones that do not exist."""
    usable = require_usable_sources(backend, principal)
    wanted = (name_or_id or "").strip()
    if not wanted:
        return _only_source(usable)
    # The name first: a source can be called "2024".
    for is_wanted in (lambda s: s.name == wanted, lambda s: str(s.id) == wanted):
        if found := next(filter(is_wanted, usable), None):
            return found
    return _source_named(wanted, usable)


def _only_source(usable: list[DataSourceInfo]) -> DataSourceInfo:
    if len(usable) == 1:
        return usable[0]
    raise ToolError(
        f"Say which data source to use: {_names(usable)}. Call "
        "list_sources for details."
    )


def _source_named(name: str, usable: list[DataSourceInfo]) -> DataSourceInfo:
    in_any_case = [
        source for source in usable if _same_letters(source.name) == _same_letters(name)
    ]
    if len(in_any_case) == 1:
        return in_any_case[0]
    if in_any_case:
        raise ToolError(
            f'Several data sources are called "{name}" in different case: '
            f"{_names(in_any_case)}. Use the exact name or the id."
        )
    raise ToolError(
        f'No data source "{name}" that you can use. Available: {_names(usable)}.'
    )


def _same_letters(name: str) -> str:
    """A model may write the same letters another way."""
    return unicodedata.normalize("NFKC", name).casefold()


def _names(sources: list[DataSourceInfo]) -> str:
    names = [
        f"{source.name} (id {source.id})" for source in sources[:MOST_NAMES_LISTED]
    ]
    if len(sources) > MOST_NAMES_LISTED:
        names.append(f"and {len(sources) - MOST_NAMES_LISTED} more")
    return ", ".join(names)
