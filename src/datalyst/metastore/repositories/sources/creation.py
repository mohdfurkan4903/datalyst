import psycopg

from datalyst.core.connection import ConnectionSettings
from datalyst.core.exceptions import ConfigurationError
from datalyst.core.models import DataSourceInfo, LLMDataPolicy
from datalyst.core.names import personal_name
from datalyst.metastore.repositories.sources.connections import encrypt_connection
from datalyst.metastore.repositories.sources.lookups import SOURCE_COLUMNS
from datalyst.metastore.repositories.sources.part import SourcePart

# With a user's id: held while their sources are counted and one is added, so
# uploads sent at the same moment can't all pass the check.
OWNER_LOCK = 721_042

INSERT_SOURCE = f"""
INSERT INTO data_sources (
    name, kind, connection_url, connection_options,
    include_schemas, llm_data_policy, sync_interval_seconds,
    owner_id, open_to_all
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
RETURNING {SOURCE_COLUMNS}
"""


class SourceCreation(SourcePart):
    def create(
        self,
        name: str,
        kind: str,
        connection: ConnectionSettings | str,
        *,
        include_schemas: list[str] | None = None,
        llm_data_policy: LLMDataPolicy = LLMDataPolicy.ROWS,
        sync_interval_seconds: int = 300,
        owner_id: int | None = None,
        open_to_all: bool = True,
        max_owned: int | None = None,
    ) -> DataSourceInfo:
        """Add a source. A private one (not open to all) is usable by its owner.
        ``max_owned`` is how many the owner may have, besides the one for files
        attached in chats."""
        if isinstance(connection, str):
            connection = ConnectionSettings(url=connection)
        values = (
            name,
            kind,
            *encrypt_connection(connection, self._secrets),
            include_schemas or [],
            llm_data_policy.value,
            sync_interval_seconds,
            owner_id,
            open_to_all,
        )
        try:
            with self._pool.connection() as conn, conn.transaction():
                if owner_id is not None and max_owned is not None:
                    _refuse_when_full(conn, owner_id, max_owned)
                row = conn.execute(INSERT_SOURCE, values).fetchone()
                if owner_id is not None and not open_to_all:
                    conn.execute(
                        "INSERT INTO source_users (source_id, user_id) VALUES (%s, %s)",
                        (row["id"], owner_id),
                    )
        except psycopg.errors.UniqueViolation as e:
            raise ConfigurationError(f"A data source named '{name}' exists.") from e
        except psycopg.errors.CheckViolation as e:
            raise ConfigurationError(
                "Invalid data source name: use lowercase letters, digits, '-' and "
                "'_' (up to 63 characters), starting with a letter or digit."
            ) from e
        return DataSourceInfo(**row)

    def check_room(self, owner_id: int, most: int) -> None:
        """Refuse when a user already has as many sources as they may."""
        with self._pool.connection() as conn:
            _refuse_when_full(conn, owner_id, most)


def _refuse_when_full(conn: psycopg.Connection, owner_id: int, most: int) -> None:
    conn.execute("SELECT pg_advisory_xact_lock(%s, %s)", (OWNER_LOCK, owner_id))
    owned = conn.execute(
        "SELECT count(*) AS n FROM data_sources WHERE owner_id = %s AND name <> %s",
        (owner_id, personal_name(owner_id)),
    ).fetchone()["n"]
    if owned >= most:
        raise ConfigurationError(
            f"You can have up to {most} uploaded sources. "
            "Delete one, or add more files to an existing source."
        )
