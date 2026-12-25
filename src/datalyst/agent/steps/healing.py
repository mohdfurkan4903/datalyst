import re
from collections.abc import Callable

from datalyst.agent.prompts import render_schema
from datalyst.agent.state import AgentState
from datalyst.agent.steps.showing_tables import show_tables
from datalyst.catalog import SchemaRetriever
from datalyst.catalog.query_tables import referenced_tables, resolve_tables
from datalyst.core.interfaces import DataSource
from datalyst.core.models import DataSchema

# Reads the tables from the database again; it is given those a query used.
ReadCatalogAgain = Callable[[list[str]], DataSchema]

# How the databases say that a table or column is missing. The connectors for SQLite,
# Oracle, ClickHouse and MongoDB use PostgreSQL's words.
_SCHEMA_MISSING = re.compile(
    r"""
      \b(relation|column)\b .+ \bdoes\ not\ exist     # PostgreSQL
    | ^Table\ '.+'\ doesn't\ exist | ^Unknown\ column\b  # MySQL
    | \bInvalid\ (object|column)\ name\b               # SQL Server
    | \bTable\ with\ name\ .+\ does\ not\ exist        # uploaded files
    | \bcolumn\ ".+"\ not\ found\b
    | \bdoes\ not\ have\ a\ column\ named\b
    """,
    re.IGNORECASE | re.VERBOSE,
)


class CatalogHealer:
    """Reads the catalog again, once, when a query fails because the database has
    changed since."""

    def __init__(
        self,
        read_catalog_again: ReadCatalogAgain | None,
        datasource: DataSource,
        retriever: SchemaRetriever,
    ) -> None:
        self._read_catalog_again = read_catalog_again
        self._datasource = datasource
        self._retriever = retriever

    def can_help(self, state: AgentState) -> bool:
        if self._read_catalog_again is None or state.get("healed"):
            return False
        return bool(_SCHEMA_MISSING.search(state["error"]))

    def heal(self, state: AgentState) -> AgentState:
        assert self._read_catalog_again is not None
        known, missing = resolve_tables(
            referenced_tables(state.get("query") or "", self._datasource.sql_dialect),
            state["catalog"],
            self._datasource.default_schema,
        )
        catalog = self._read_catalog_again([*known, *missing])
        tables_of_query = [
            table for table in catalog.tables if table.qualified_name in known
        ]
        return {
            "catalog": catalog,
            "healed": True,
            "heal_schema": render_schema(DataSchema(tables=tables_of_query)),
            **show_tables(
                self._retriever,
                catalog,
                [*state["tables"], *known],
                state["candidates"],
            ),
        }
