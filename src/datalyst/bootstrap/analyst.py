from langchain_core.embeddings import Embeddings

from datalyst.agent import AnalystAgent
from datalyst.agent.wording import AnswerWriter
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
from datalyst.core.models import DataSchema, DataSourceInfo, LLMDataPolicy
from datalyst.llm import create_chat_model, embedding_model_name
from datalyst.metastore import Metastore
from datalyst.services import AnalystRegistry, AnalystService, ConfigService

SECONDS_FOR_WORDS = 20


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
    writer = build_writer(settings, source)
    return AnalystService(datasource, catalog, agent, writer)


def build_writer(settings: Settings, source: DataSourceInfo) -> AnswerWriter | None:
    """None when no rows of an answer may be sent to the AI model: the admin turned
    this off, or the source's own policy forbids it."""
    if not settings.answers_in_words or source.llm_data_policy != LLMDataPolicy.ROWS:
        return None
    # The rows are ready and someone waits for them.
    hurried = {
        "llm_timeout_seconds": min(settings.llm_timeout_seconds, SECONDS_FOR_WORDS),
        "llm_max_retries": 0,
    }
    return AnswerWriter(create_chat_model(settings.model_copy(update=hurried)))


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
