from datalyst.metastore.repositories.sources.access import SourceAccessRules
from datalyst.metastore.repositories.sources.connections import SourceConnections
from datalyst.metastore.repositories.sources.creation import SourceCreation
from datalyst.metastore.repositories.sources.health import SourceHealth
from datalyst.metastore.repositories.sources.records import SourceRecords


class SourceRepository(
    SourceCreation,
    SourceRecords,
    SourceConnections,
    SourceAccessRules,
    SourceHealth,
):
    """Data sources. Every part works on its own and has its own file."""
