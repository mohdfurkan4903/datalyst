from collections.abc import Sequence
from dataclasses import dataclass, field

from datalyst.core.models import ColumnRef, GlossaryTerm, TableRef
from datalyst.metastore.repositories.catalog.curation import (
    describe,
    describe_whole_source,
)
from datalyst.metastore.repositories.catalog.part import CatalogPart
from datalyst.metastore.repositories.catalog.relationships import link
from datalyst.metastore.repositories.catalog.version import bump_version
from datalyst.metastore.repositories.knowledge import save_term


@dataclass(frozen=True)
class ApprovedDescription:
    """Of the source itself without a ``table``, of the table without a ``column``."""

    table: TableRef | None
    column: str | None
    text: str


@dataclass(frozen=True)
class Approved:
    descriptions: Sequence[ApprovedDescription] = field(default_factory=list)
    terms: Sequence[GlossaryTerm] = field(default_factory=list)
    links: Sequence[tuple[ColumnRef, ColumnRef]] = field(default_factory=list)


class ApprovedSuggestions(CatalogPart):
    def save_approved(self, source_id: int, approved: Approved) -> None:
        """All of it, or nothing if any of it can't be saved."""
        with self._pool.connection() as conn, conn.transaction():
            for each in approved.descriptions:
                if each.table is None:
                    describe_whole_source(conn, source_id, each.text)
                else:
                    describe(conn, source_id, each.table, each.column, each.text)
            for term in approved.terms:
                save_term(conn, source_id, term, keep_query=True)
            for child, parent in approved.links:
                link(conn, source_id, child, parent)
            bump_version(conn, source_id)
