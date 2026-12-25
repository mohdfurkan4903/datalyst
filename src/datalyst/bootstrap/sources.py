from datalyst.catalog import SchemaCatalog
from datalyst.config import Settings
from datalyst.connectors import create_datasource
from datalyst.core.exceptions import ConfigurationError
from datalyst.core.interfaces import CatalogIntrospector, DataSource
from datalyst.core.models import DataSourceInfo, TableRef
from datalyst.metastore import Metastore
from datalyst.sync import SourceSynchronizer, profile_table_request


def open_datasource(
    settings: Settings, metastore: Metastore, source: DataSourceInfo
) -> DataSource:
    return create_datasource(
        metastore.sources.connection(source.id), settings, source.include_schemas
    )


def build_synchronizer(
    settings: Settings,
    metastore: Metastore,
    source: DataSourceInfo,
    datasource: DataSource,
) -> SourceSynchronizer:
    if not isinstance(datasource, CatalogIntrospector):
        raise ConfigurationError(f"The {source.kind} connector cannot be synced.")
    return SourceSynchronizer(
        metastore.catalog,
        metastore.sources,
        source.id,
        datasource,
        settings.sync_batch_size,
    )


def build_catalog(
    settings: Settings,
    metastore: Metastore,
    source: DataSourceInfo,
    datasource: DataSource,
) -> SchemaCatalog:
    return SchemaCatalog(
        metastore.catalog,
        source.id,
        build_synchronizer(settings, metastore, source, datasource),
    )


def list_tables_now(
    settings: Settings, metastore: Metastore, source: DataSourceInfo
) -> None:
    """Make uploaded tables known without waiting for the worker, so that a question
    sent along with a file finds them."""
    datasource = open_datasource(settings, metastore, source)
    try:
        synchronizer = build_synchronizer(settings, metastore, source, datasource)
        sync_and_plan_profiles(metastore, source, synchronizer)
    finally:
        datasource.close()


def sync_and_plan_profiles(
    metastore: Metastore, source: DataSourceInfo, synchronizer: SourceSynchronizer
) -> None:
    """Reads the tables at once. The worker looks at their values later."""
    summary = synchronizer.sync_now()
    metastore.jobs.enqueue_many(
        profile_table_request(source.id, TableRef.parse(name))
        for name in [*summary.added, *summary.altered]
    )
