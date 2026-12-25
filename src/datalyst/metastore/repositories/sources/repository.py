from datalyst.metastore.repositories.sources.connections import SourceConnections
from datalyst.metastore.repositories.sources.creation import SourceCreation
from datalyst.metastore.repositories.sources.health import SourceHealth
from datalyst.metastore.repositories.sources.records import SourceRecords
from datalyst.metastore.repositories.sources.users import SourceUsers


class SourceRepository(
    SourceCreation,
    SourceRecords,
    SourceConnections,
    SourceUsers,
    SourceHealth,
):
    """Data sources. Every part works on its own and has its own file."""
