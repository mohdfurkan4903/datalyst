from collections.abc import Mapping

from datalyst.core.models import (
    Column,
    ColumnProfile,
    DataSchema,
    ForeignKey,
    RelationshipOrigin,
    Table,
    TableRef,
)
from datalyst.metastore.repositories.catalog.lookups import (
    find_column_ids,
    schemas_and_names,
)
from datalyst.metastore.repositories.catalog.part import CatalogPart
from datalyst.metastore.repositories.catalog.relationships import JOIN_CONFIDENCE
from datalyst.metastore.repositories.catalog.schema_queries import (
    LOAD_COLUMNS,
    LOAD_RELATIONSHIPS,
    LOAD_SOURCE,
    LOAD_TABLES,
)


class SchemaLoader(CatalogPart):
    """Reads the catalog as a schema that questions are answered with."""

    def version(self, source_id: int) -> int:
        """Goes up with every change of the catalog. 0 is a source never read."""
        with self._pool.connection() as conn:
            row = conn.execute(
                "SELECT catalog_version FROM data_sources WHERE id = %s", (source_id,)
            ).fetchone()
        return row["catalog_version"] if row else 0

    def load_schema(
        self,
        source_id: int,
        min_confidence: float = JOIN_CONFIDENCE,
        *,
        tables: list[TableRef] | None = None,
        origins: list[RelationshipOrigin] | None = None,
        ai_descriptions: bool = True,
    ) -> DataSchema:
        """``tables`` and ``origins`` limit the result; None means all of them."""
        schemas, names = (None, None) if tables is None else schemas_and_names(tables)
        params = {
            "source": source_id,
            "ai": ai_descriptions,
            "min_confidence": min_confidence,
            "origins": [o.value for o in origins] if origins else None,
            "schemas": schemas,
            "names": names,
        }
        with self._pool.connection() as conn:
            source_row = conn.execute(LOAD_SOURCE, params).fetchone()
            table_rows = conn.execute(LOAD_TABLES, params).fetchall()
            column_rows = conn.execute(LOAD_COLUMNS, params).fetchall()
            relationship_rows = conn.execute(LOAD_RELATIONSHIPS, params).fetchall()

        found = {row["id"]: _table(row) for row in table_rows}
        for row in column_rows:
            table = found[row["table_id"]]
            table.columns.append(_column(row))
            if row["is_primary_key"]:
                table.primary_key.append(row["name"])
        for row in relationship_rows:
            if table := found.get(row["table_id"]):
                table.foreign_keys.append(_foreign_key(row))
        return DataSchema(
            description=source_row["description"] if source_row else None,
            tables=list(found.values()),
        )

    def object_ids(self, source_id: int) -> dict[tuple[str, str, str | None], int]:
        """The id of each column by schema, table and column, and of each table with
        None as the column."""
        with self._pool.connection() as conn:
            tables = conn.execute(
                """
                SELECT id, schema_name, name FROM catalog_tables
                WHERE source_id = %s AND removed_at IS NULL
                """,
                (source_id,),
            ).fetchall()
            column_ids = find_column_ids(conn, source_id)
        table_ids = {
            (row["schema_name"], row["name"], None): row["id"] for row in tables
        }
        return {**table_ids, **column_ids}


def _table(row: Mapping) -> Table:
    return Table(
        schema_name=row["schema_name"],
        name=row["name"],
        kind=row["kind"],
        row_estimate=row["row_estimate"],
        description=row["description"],
        synonyms=row["synonyms"],
        example_questions=row["example_questions"],
    )


def _column(row: Mapping) -> Column:
    return Column(
        name=row["name"],
        data_type=row["data_type"],
        nullable=row["nullable"],
        description=row["description"],
        sample_values=row["sample_values"],
        synonyms=row["synonyms"],
        profile=ColumnProfile(**row["profile"]) if row["profile"] else None,
    )


def _foreign_key(row: Mapping) -> ForeignKey:
    return ForeignKey(
        column=row["column_name"],
        references_table=row["references_table"],
        references_column=row["references_column"],
    )
