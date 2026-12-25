from datalyst.bootstrap.durations import limited_duration
from datalyst.bootstrap.optional_models import description_model, embeddings_model
from datalyst.config import Settings
from datalyst.llm import embedding_model_name
from datalyst.metastore import Metastore
from datalyst.services import ConfigService
from datalyst.sync import DataSourceProvider, JobContext, SyncWorker, WorkerSetup


def build_worker(metastore: Metastore, config: ConfigService) -> SyncWorker:
    """A sync worker that rebuilds its models and connections when settings change."""
    version_in_use = config.version()

    def setup_if_settings_changed() -> WorkerSetup | None:
        nonlocal version_in_use
        version = config.version()
        if version == version_in_use:
            return None
        version_in_use = version
        return _worker_setup(config.current(), metastore)

    return SyncWorker(
        _worker_setup(config.current(), metastore),
        reconfigure=setup_if_settings_changed,
    )


def _worker_setup(settings: Settings, metastore: Metastore) -> WorkerSetup:
    return WorkerSetup(
        _job_context(settings, metastore),
        poll_interval=settings.sync_poll_interval_seconds,
        lease=limited_duration(seconds=settings.sync_lease_seconds),
        keep_traces=limited_duration(days=settings.tracing_keep_days),
    )


def _job_context(settings: Settings, metastore: Metastore) -> JobContext:
    describing = settings.describe_settings()
    return JobContext(
        metastore,
        DataSourceProvider(settings, metastore),
        batch_size=settings.sync_batch_size,
        profile_sample_rows=settings.sync_profile_sample_rows,
        profile_max_age=limited_duration(hours=settings.sync_profile_max_age_hours),
        llm=description_model(describing) if settings.describe_enabled else None,
        llm_model=f"{describing.llm_provider}:{describing.llm_model}",
        describe_sample_rows=settings.describe_sample_rows,
        embeddings=embeddings_model(settings),
        embedding_model=embedding_model_name(settings),
        embed_columns=settings.embeddings_columns,
    )
