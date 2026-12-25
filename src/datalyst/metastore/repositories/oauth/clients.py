from datalyst.core.models import OAuthClient
from datalyst.metastore.repositories.oauth.part import OAuthPart
from datalyst.metastore.repositories.tokens import token_hash


class Clients(OAuthPart):
    """The apps that registered themselves."""

    def add_client(
        self, client: OAuthClient, secret: str | None, max_unused: int
    ) -> None:
        """Register an app. Anyone can do this, so of the apps no user has ever
        approved only the newest ``max_unused`` are kept."""
        with self._pool.connection() as conn, conn.transaction():
            conn.execute(
                """
                INSERT INTO oauth_clients (id, name, redirect_uris, auth_method, secret_hash)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (
                    client.id,
                    client.name,
                    client.redirect_uris,
                    client.auth_method,
                    token_hash(secret) if secret else None,
                ),
            )
            conn.execute(
                """
                DELETE FROM oauth_clients WHERE id IN (
                    SELECT id FROM oauth_clients WHERE last_used_at IS NULL
                    ORDER BY created_at DESC, id OFFSET %s
                )
                """,
                (max_unused,),
            )

    def client(self, client_id: str) -> OAuthClient | None:
        with self._pool.connection() as conn:
            row = conn.execute(
                "SELECT id, name, redirect_uris, auth_method, secret_hash "
                "FROM oauth_clients WHERE id = %s",
                (client_id,),
            ).fetchone()
        return OAuthClient(**row) if row else None
