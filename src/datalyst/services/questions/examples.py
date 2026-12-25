from datalyst.core.models import DataSourceInfo, SourceExample
from datalyst.metastore import Metastore
from datalyst.services.questions.in_turn import in_turn
from datalyst.services.questions.suggesting import source_choice


def examples_of_each(
    metastore: Metastore, sources: list[DataSourceInfo], limit: int
) -> list[SourceExample]:
    """Saved examples of these sources, one of each in turn."""
    examples = [_examples_of(metastore, source) for source in sources]
    return in_turn(examples)[:limit]


def _examples_of(metastore: Metastore, source: DataSourceInfo) -> list[SourceExample]:
    """Those whose tables all still exist."""
    examples = metastore.knowledge.examples(source.id)
    if not examples:
        return []
    tables = {
        table.qualified_name for table in metastore.catalog.fingerprints(source.id)
    }
    return [
        SourceExample(
            id=example.id, question=example.question, source=source_choice(source)
        )
        for example in examples
        if tables.issuperset(example.tables)
    ]
