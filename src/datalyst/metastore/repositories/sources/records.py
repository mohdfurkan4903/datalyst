from collections.abc import Sequence
from typing import Any

from datalyst.core.exceptions import ConfigurationError
from datalyst.core.models import DataSourceInfo, LLMDataPolicy
from datalyst.metastore.repositories.sources.lookups import (
    SOURCE_COLUMNS,
    find_source,
    source_not_found,
)
from datalyst.metastore.repositories.sources.part import SourcePart

CHANGEABLE_FIELDS = {"include_schemas", "llm_data_policy", "sync_interval_seconds"}


class SourceRecords(SourcePart):
    def get(self, source_id: int) -> DataSourceInfo:
        return find_source(self._pool, "id", source_id)

    def get_by_name(self, name: str) -> DataSourceInfo:
        return find_source(self._pool, "name", name)

    def all(self) -> list[DataSourceInfo]:
        with self._pool.connection() as conn:
            rows = conn.execute(
                f"SELECT {SOURCE_COLUMNS} FROM data_sources ORDER BY name"
            ).fetchall()
        return [DataSourceInfo(**row) for row in rows]

    def owned_by(self, user_id: int, kinds: Sequence[str]) -> list[DataSourceInfo]:
        with self._pool.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT {SOURCE_COLUMNS} FROM data_sources
                WHERE owner_id = %s AND kind = ANY(%s)
                ORDER BY name
                """,
                (user_id, list(kinds)),
            ).fetchall()
        return [DataSourceInfo(**row) for row in rows]

    def update(self, source_id: int, **fields: Any) -> DataSourceInfo:
        """Changes any of ``CHANGEABLE_FIELDS``."""
        unknown = set(fields) - CHANGEABLE_FIELDS
        if unknown:
            raise ConfigurationError(f"Cannot update: {', '.join(sorted(unknown))}")
        if not fields:
            return self.get(source_id)
        values = {name: _stored_value(value) for name, value in fields.items()}
        assignments = ", ".join(f"{name} = %({name})s" for name in values)
        with self._pool.connection() as conn:
            row = conn.execute(
                f"""
                UPDATE data_sources SET {assignments}, updated_at = now()
                WHERE id = %(id)s RETURNING {SOURCE_COLUMNS}
                """,
                {**values, "id": source_id},
            ).fetchone()
        if row is None:
            raise source_not_found(source_id)
        return DataSourceInfo(**row)

    def delete(self, source_id: int) -> None:
        with self._pool.connection() as conn:
            deleted = conn.execute(
                "DELETE FROM data_sources WHERE id = %s", (source_id,)
            ).rowcount
        if not deleted:
            raise source_not_found(source_id)


def _stored_value(value: Any) -> Any:
    return value.value if isinstance(value, LLMDataPolicy) else value
