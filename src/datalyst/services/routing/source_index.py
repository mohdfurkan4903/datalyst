from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from datalyst.catalog.search import BM25TableSearch, tokenize
from datalyst.core.models import (
    Column,
    DataSchema,
    DataSourceInfo,
    LLMDataPolicy,
    Table,
)

# What the model is shown: enough to tell sources apart, and still a small call.
MAX_TABLES_SHOWN = 12
MAX_COLUMNS_SHOWN = 12


@dataclass(frozen=True)
class RankedSource:
    source: DataSourceInfo
    score: float
    coverage: float  # the share of the question's words that it matches
    tables: list[Table]  # those to show the model


@dataclass(frozen=True)
class _Entry:
    source_id: int
    table: Table | None  # None for the entry of the source itself


class SourceIndex:
    """The tables of several sources in one search, plus an entry for each source
    itself: its name, description and vocabulary, also when no table is known yet."""

    def __init__(
        self,
        sources: Sequence[DataSourceInfo],
        tables: Mapping[int, list[Table]],
        vocabulary: Mapping[int, list[str]],
    ) -> None:
        searched: list[Table] = []
        self._entries: list[_Entry] = []  # in the same order
        for source in sources:
            searched.append(_source_as_table(source, vocabulary.get(source.id, [])))
            self._entries.append(_Entry(source.id, table=None))
            for table in tables[source.id]:
                searched.append(_searchable(table, source))
                self._entries.append(_Entry(source.id, _only_names(table)))
        self._search = BM25TableSearch(DataSchema(tables=searched))

    def rank(
        self, question: str, sources: Sequence[DataSourceInfo]
    ) -> list[RankedSource]:
        """A source scores, for each word of the question, as its best table does.
        Adding up all tables instead would favor whichever source has the most."""
        words = set(tokenize(question))
        best_scores: dict[int, dict[str, float]] = defaultdict(dict)
        entry_scores: dict[int, float] = defaultdict(float)
        for word in words:
            for place, score in self._search.scores([word]).items():
                of_source = best_scores[self._entries[place].source_id]
                of_source[word] = max(of_source.get(word, 0.0), score)
                entry_scores[place] += score
        ranked = [
            RankedSource(
                source,
                score=sum(best_scores[source.id].values()),
                coverage=len(best_scores[source.id]) / len(words) if words else 0.0,
                tables=self._tables_to_show(source.id, entry_scores, words),
            )
            for source in sources
        ]
        return sorted(ranked, key=lambda source: source.score, reverse=True)

    def _tables_to_show(
        self, source_id: int, entry_scores: Mapping[int, float], words: set[str]
    ) -> list[Table]:
        places = [
            place
            for place, entry in enumerate(self._entries)
            if entry.source_id == source_id and entry.table is not None
        ]
        places.sort(key=lambda place: entry_scores.get(place, 0.0), reverse=True)
        return [
            _with_few_columns(self._entries[place].table, words)
            for place in places[:MAX_TABLES_SHOWN]
        ]


def _source_as_table(source: DataSourceInfo, vocabulary: list[str]) -> Table:
    return Table(
        schema_name="",
        name=source.name,
        description=source.description,
        example_questions=vocabulary,
    )


def _searchable(table: Table, source: DataSourceInfo) -> Table:
    """Without example values if the source's policy is to give only names: which
    tables are shown to the model would otherwise depend on them."""
    if source.llm_data_policy != LLMDataPolicy.NAMES:
        return table
    columns = [
        column.model_copy(update={"sample_values": []}) for column in table.columns
    ]
    return table.model_copy(update={"columns": columns})


def _only_names(table: Table) -> Table:
    """Only what the model is shown stays in memory."""
    return Table(
        schema_name=table.schema_name,
        name=table.name,
        description=table.description,
        columns=[Column(name=column.name, data_type="") for column in table.columns],
    )


def _with_few_columns(table: Table, words: set[str]) -> Table:
    """Those the question mentions first."""
    columns = sorted(
        table.columns, key=lambda column: words.isdisjoint(tokenize(column.name))
    )
    return table.model_copy(update={"columns": columns[:MAX_COLUMNS_SHOWN]})
