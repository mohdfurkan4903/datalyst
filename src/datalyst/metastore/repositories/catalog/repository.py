from datalyst.metastore.repositories.catalog.approved import ApprovedSuggestions
from datalyst.metastore.repositories.catalog.curation import Curation
from datalyst.metastore.repositories.catalog.descriptions import AiDescriptions
from datalyst.metastore.repositories.catalog.inferred_relationships import (
    InferredRelationships,
)
from datalyst.metastore.repositories.catalog.profiles import Profiles
from datalyst.metastore.repositories.catalog.relationships import Relationships
from datalyst.metastore.repositories.catalog.schema_loader import SchemaLoader
from datalyst.metastore.repositories.catalog.table_sync import TableSync


class CatalogRepository(
    TableSync,
    SchemaLoader,
    Profiles,
    AiDescriptions,
    Curation,
    ApprovedSuggestions,
    Relationships,
    InferredRelationships,
):
    """What Datalyst knows about the tables of each source. Every part works on its
    own and has its own file."""
