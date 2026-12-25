from datalyst.config import BootSettings
from datalyst.core import isolated
from datalyst.core.exceptions import ConfigurationError
from datalyst.metastore import Metastore


def open_metastore(boot: BootSettings) -> Metastore:
    return Metastore.connect(
        boot.require_metastore_url(),
        min_size=boot.metastore_pool_min_size,
        max_size=boot.metastore_pool_max_size,
    )


def open_ready_metastore(boot: BootSettings) -> Metastore:
    """Open the metastore and fail clearly if migrations have not been applied."""
    isolated.protect_server()  # every process that has the keys comes by here
    metastore = open_metastore(boot)
    try:
        pending = metastore.pending_migrations()
    except Exception:
        metastore.close()
        raise
    if pending:
        metastore.close()
        raise ConfigurationError(
            f"Metastore needs migrations ({', '.join(pending)}). Run: datalyst migrate"
        )
    return metastore
