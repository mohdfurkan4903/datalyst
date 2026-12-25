import json
from collections.abc import Mapping

from datalyst.core.connection import ConnectionSettings
from datalyst.metastore.repositories.sources.lookups import source_not_found
from datalyst.metastore.repositories.sources.part import SourcePart
from datalyst.security.secrets import SecretBox


class SourceConnections(SourcePart):
    """How the sources are reached. Addresses and connection options hold passwords
    and keys, so both are stored encrypted."""

    def connection(self, source_id: int) -> ConnectionSettings:
        """The full connection, secrets decrypted: for connecting, never for
        showing (see ``core.connection.describe``)."""
        with self._pool.connection() as conn:
            row = conn.execute(
                "SELECT connection_url, connection_options FROM data_sources "
                "WHERE id = %s",
                (source_id,),
            ).fetchone()
        if row is None:
            raise source_not_found(source_id)
        return _decrypt_connection(row, self._secrets)

    def connection_url(self, source_id: int) -> str:
        return self.connection(source_id).url

    def set_connection(self, source_id: int, connection: ConnectionSettings) -> None:
        url, options = encrypt_connection(connection, self._secrets)
        with self._pool.connection() as conn:
            updated = conn.execute(
                """
                UPDATE data_sources
                SET connection_url = %s, connection_options = %s, updated_at = now()
                WHERE id = %s
                """,
                (url, options, source_id),
            ).rowcount
        if not updated:
            raise source_not_found(source_id)

    def set_connection_url(self, source_id: int, connection_url: str) -> None:
        """Change only the address, keeping TLS, SSH and cloud settings."""
        current = self.connection(source_id)
        self.set_connection(
            source_id, current.model_copy(update={"url": connection_url})
        )

    def reencrypt(self) -> int:
        """Encrypt what was stored before a key was set, or with an old key.
        Returns how many sources were rewritten."""
        if not self._secrets.enabled:
            return 0
        with self._pool.connection() as conn, conn.transaction():
            rows = conn.execute(
                "SELECT id, connection_url, connection_options FROM data_sources "
                "FOR UPDATE"
            ).fetchall()
            outdated = [row for row in rows if _is_outdated(row, self._secrets)]
            for row in outdated:
                url, options = row["connection_url"], row["connection_options"]
                conn.execute(
                    "UPDATE data_sources SET connection_url = %s, "
                    "connection_options = %s WHERE id = %s",
                    (
                        self._secrets.rewrite(url),
                        self._secrets.rewrite(options) if options else None,
                        row["id"],
                    ),
                )
        return len(outdated)


def encrypt_connection(
    connection: ConnectionSettings, secrets: SecretBox
) -> tuple[str, str | None]:
    """The address and the options, as they are stored."""
    options = connection.options()
    return (
        secrets.encrypt(connection.url),
        secrets.encrypt(json.dumps(options)) if options else None,
    )


def _decrypt_connection(row: Mapping, secrets: SecretBox) -> ConnectionSettings:
    options = row["connection_options"]
    return ConnectionSettings.from_parts(
        secrets.decrypt(row["connection_url"]),
        json.loads(secrets.decrypt(options)) if options else None,
    )


def _is_outdated(row: Mapping, secrets: SecretBox) -> bool:
    options = row["connection_options"]
    return secrets.needs_rewrite(row["connection_url"]) or bool(
        options and secrets.needs_rewrite(options)
    )
