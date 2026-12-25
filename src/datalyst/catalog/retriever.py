from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from datalyst.catalog.foreign_keys import ForeignKeyGraph
from datalyst.catalog.ranking import central_first, fuse
from datalyst.catalog.search import BM25TableSearch, TableSearch
from datalyst.core.models import (
    DataSchema,
    GlossaryTerm,
    Table,
    ValueHint,
    VerifiedQuery,
)
from datalyst.enrichment.relationships import is_noise_table

IndexFactory = Callable[[DataSchema], TableSearch]


@dataclass
class Signals:
    """What else is known about the words of a question."""

    rankings: list[list[str]] = field(default_factory=list)
    value_hints: list[ValueHint] = field(default_factory=list)
    glossary: list[GlossaryTerm] = field(default_factory=list)
    examples: list[VerifiedQuery] = field(default_factory=list)


@dataclass
class Candidates:
    """Tables a question may be about, the likeliest first. ``searched`` is False for
    a small schema: then they are all its tables, in their own order."""

    tables: list[str]
    scores: dict[str, float] = field(default_factory=dict)
    value_hints: list[ValueHint] = field(default_factory=list)
    glossary: list[GlossaryTerm] = field(default_factory=list)
    examples: list[VerifiedQuery] = field(default_factory=list)
    searched: bool = True


@dataclass(frozen=True)
class _IndexedSchema:
    schema: DataSchema
    search: TableSearch
    foreign_keys: ForeignKeyGraph


class SchemaRetriever:
    def __init__(
        self,
        *,
        search_above_tables: int = 30,
        top_k: int = 10,
        max_tables: int = 20,
        candidate_limit: int = 30,
        max_join_hops: int = 3,
        min_relative_score: float = 0.2,
        index_factory: IndexFactory = BM25TableSearch,
    ) -> None:
        self._search_above_tables = search_above_tables
        self._top_k = top_k
        self._max_tables = max_tables
        self._candidate_limit = candidate_limit
        self._fallback_limit = 2 * candidate_limit
        self._max_join_hops = max_join_hops
        self._min_relative_score = min_relative_score
        self._index_factory = index_factory
        self._latest_index: _IndexedSchema | None = None

    @property
    def top_k(self) -> int:
        return self._top_k

    def needs_search(self, schema: DataSchema) -> bool:
        return len(schema.tables) > self._search_above_tables

    def candidates(
        self, schema: DataSchema, question: str, terms: Sequence[str] = ()
    ) -> Candidates:
        signals = _about_existing_tables(self._signals(schema, question, terms), schema)
        if not self.needs_search(schema):
            return Candidates(
                tables=[table.qualified_name for table in schema.tables],
                value_hints=signals.value_hints,
                glossary=signals.glossary,
                examples=signals.examples,
                searched=False,
            )
        scored = self._search(schema, question, terms, signals)
        return Candidates(
            tables=[name for name, _ in scored],
            scores={name: round(score, 5) for name, score in scored},
            value_hints=signals.value_hints,
            glossary=signals.glossary,
            examples=signals.examples,
        )

    def assemble(self, schema: DataSchema, tables: Sequence[str]) -> DataSchema:
        """The part of the schema with these tables and those that join them."""
        by_name = {table.qualified_name: table for table in schema.tables}
        wanted = [name for name in dict.fromkeys(tables) if name in by_name]
        if not wanted:
            return DataSchema()
        limit = self._max_tables
        if not self.needs_search(schema):
            # A small schema is shown whole: nothing chose what to leave out.
            limit = max(limit, len(wanted))
        connected = self._index(schema).foreign_keys.connect(
            wanted, limit, self._max_join_hops
        )
        return DataSchema(tables=[by_name[name] for name in connected])

    def retrieve(
        self, schema: DataSchema, terms: Sequence[str], force: bool = False
    ) -> DataSchema:
        if not force and not self.needs_search(schema):
            return schema
        ranked = self._keyword_ranking(schema, [" ".join(terms)])
        return self.assemble(schema, ranked[: self._top_k])

    def _signals(
        self, schema: DataSchema, question: str, terms: Sequence[str]
    ) -> Signals:
        """For a retriever that knows more than the schema."""
        return Signals()

    def _search(
        self,
        schema: DataSchema,
        question: str,
        terms: Sequence[str],
        signals: Signals,
    ) -> list[tuple[str, float]]:
        """The tables that match best, with their scores."""
        eligible = {
            table.qualified_name
            for table in schema.tables
            if not is_noise_table(table) or _is_named_in(question, table)
        }
        rankings = [
            self._keyword_ranking(schema, [question, *terms]),
            *signals.rankings,
            [hint.table for hint in signals.value_hints],
            [table for example in signals.examples for table in example.tables],
        ]
        scored = fuse(
            [[name for name in ranking if name in eligible] for ranking in rankings]
        )
        if scored:
            return scored[: self._candidate_limit]
        # Nothing matched (cryptic names, no descriptions yet). Showing the
        # model no tables guarantees a wrong answer; let it pick from a list.
        fallback = central_first(schema, eligible)[: self._fallback_limit]
        return [(name, 0.0) for name in fallback]

    def _keyword_ranking(self, schema: DataSchema, terms: Sequence[str]) -> list[str]:
        hits = self._index(schema).search.search(terms, self._candidate_limit)
        if not hits:
            return []
        lowest_score = hits[0].score * self._min_relative_score
        return [hit.name for hit in hits if hit.score >= lowest_score]

    def _index(self, schema: DataSchema) -> _IndexedSchema:
        latest = self._latest_index
        if latest is None or latest.schema is not schema:
            latest = _IndexedSchema(
                schema, self._index_factory(schema), ForeignKeyGraph(schema)
            )
            self._latest_index = latest
        return latest


def _about_existing_tables(signals: Signals, schema: DataSchema) -> Signals:
    existing = {table.qualified_name for table in schema.tables}
    return Signals(
        rankings=signals.rankings,
        value_hints=[hint for hint in signals.value_hints if hint.table in existing],
        glossary=signals.glossary,
        examples=[
            example
            for example in signals.examples
            if existing.issuperset(example.tables)
        ],
    )


def _is_named_in(question: str, table: Table) -> bool:
    return table.name.lower() in question.lower()
