from dataclasses import dataclass
from datetime import timedelta

from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel

from datalyst.metastore import Metastore
from datalyst.sync.datasources import DataSourceProvider
from datalyst.sync.synchronizer import SourceSynchronizer


@dataclass
class JobContext:
    """What the handlers of the jobs work with."""

    metastore: Metastore
    datasources: DataSourceProvider
    batch_size: int = 200
    profile_sample_rows: int = 500
    profile_max_age: timedelta = timedelta(hours=24)
    infer_delay: timedelta = timedelta(seconds=15)
    llm: BaseChatModel | None = None
    llm_model: str = ""
    describe_sample_rows: int = 5
    embeddings: Embeddings | None = None
    embedding_model: str | None = None
    embed_columns: bool = True
    embed_delay: timedelta = timedelta(seconds=10)

    def synchronizer(self, source_id: int) -> SourceSynchronizer:
        return SourceSynchronizer(
            self.metastore.catalog,
            self.metastore.sources,
            source_id,
            self.datasources.introspector(source_id),
            self.batch_size,
        )


@dataclass
class WorkerSetup:
    """What changes with the settings while a worker runs."""

    context: JobContext
    poll_interval: float = 2.0
    lease: timedelta = timedelta(minutes=15)
    keep_traces: timedelta = timedelta(days=14)
