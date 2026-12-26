from langchain_core.embeddings import Embeddings

from datalyst.agent import AnalystAgent
from datalyst.bootstrap.optional_models import embeddings_model
from datalyst.bootstrap.sources import (
    build_synchronizer,
    open_datasource,
    sync_and_plan_profiles,
)
from datalyst.catalog import MetastoreRetriever, SchemaCatalog, SchemaRetriever
from datalyst.config import Settings
from datalyst.core.exceptions import ConfigurationError
from datalyst.core.interfaces import DataSource
from datalyst.core.models import DataSchema, DataSourceInfo
from datalyst.llm import create_chat_model, embedding_model_name
from datalyst.metastore import Metastore
from datalyst.services import AnalystRegistry, AnalystService, ConfigService


def build_registry(metastore: Metastore, config: ConfigService) -> AnalystRegistry:
    return AnalystRegistry(
        metastore,
        lambda source: build_service(config.current(), metastore, source),
        settings_version=config.version,
    )


def build_service(
    settings: Settings, metastore: Metastore, source: DataSourceInfo
) -> AnalystService:
    """Without a chat model the service still runs SQL that people write, and says
    what is missing when asked a question."""
    datasource = open_datasource(settings, metastore, source)
    synchronizer = build_synchronizer(settings, metastore, source, datasource)
    catalog = SchemaCatalog(metastore.catalog, source.id, synchronizer)

    def read_tables_again(_: list[str]) -> DataSchema:
        sync_and_plan_profiles(metastore, source, synchronizer)
        return catalog.get()

    try:
        llm = create_chat_model(settings)
    except ConfigurationError as e:
        return AnalystService(datasource, catalog, e)
    retriever = build_retriever(
        settings, metastore, source, embeddings_model(settings), datasource
    )
    agent = AnalystAgent(
        llm,
        datasource,
        retriever=retriever,
        max_attempts=settings.agent_max_attempts,
        rewrite_question=settings.agent_rewrite_question,
        select_above=settings.retrieval_select_above,
        healer=read_tables_again,
    )
    return AnalystService(datasource, catalog, agent)


def build_retriever(
    settings: Settings,
    metastore: Metastore,
    source: DataSourceInfo,
    embeddings: Embeddings | None = None,
    datasource: DataSource | None = None,
) -> SchemaRetriever:
    return MetastoreRetriever(
        source.id,
        metastore.knowledge,
        metastore.embeddings,
        embeddings,
        embedding_model_name(settings),
        datasource,
        search_above_tables=settings.retrieval_search_above_tables,
        top_k=settings.retrieval_top_k,
        max_tables=settings.retrieval_max_tables,
        candidate_limit=settings.retrieval_candidates,
    )
