import threading
from collections import OrderedDict
from collections.abc import Mapping, Sequence

from datalyst.core.models import DataSourceInfo
from datalyst.metastore import Metastore
from datalyst.services.routing.source_index import SourceIndex

INDEXES_KEPT = 16


class KeptIndexes:
    """One index for each combination of sources that people may use, so that scores
    compare and nothing about any other source shows. Kept until something in the
    sources changes; the ones used last stay."""

    def __init__(self, metastore: Metastore) -> None:
        self._metastore = metastore
        self._indexes: OrderedDict[tuple, SourceIndex] = OrderedDict()
        self._lock = threading.Lock()

    def index_of(self, sources: Sequence[DataSourceInfo]) -> SourceIndex:
        vocabulary = self._metastore.knowledge.vocabulary(
            [source.id for source in sources]
        )
        key = _what_the_index_depends_on(sources, vocabulary)
        with self._lock:
            if key in self._indexes:
                self._indexes.move_to_end(key)
                return self._indexes[key]
        tables = {
            source.id: self._metastore.catalog.load_schema(source.id).tables
            for source in sources
        }
        index = SourceIndex(sources, tables, vocabulary)
        with self._lock:
            self._indexes[key] = index
            while len(self._indexes) > INDEXES_KEPT:
                self._indexes.popitem(last=False)
        return index


def _what_the_index_depends_on(
    sources: Sequence[DataSourceInfo], vocabulary: Mapping[int, list[str]]
) -> tuple:
    return tuple(
        (
            source.id,
            source.name,
            source.description,
            source.catalog_version,
            source.llm_data_policy,
            tuple(vocabulary.get(source.id, ())),
        )
        for source in sources
    )
