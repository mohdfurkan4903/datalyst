from datalyst.metastore.repositories.oauth.part import OAuthPart


class Expiry(OAuthPart):
    def purge(self, unused_client_days: int = 30) -> None:
        """Forget what expired, and apps nobody is connected to any more."""
        with self._pool.connection() as conn, conn.transaction():
            conn.execute("DELETE FROM oauth_codes WHERE expires_at < now()")
            conn.execute("DELETE FROM oauth_tokens WHERE expires_at < now()")
            conn.execute(
                """
                DELETE FROM oauth_connections c
                WHERE c.expires_at < now() OR NOT EXISTS (
                    SELECT 1 FROM oauth_tokens t WHERE t.connection_id = c.id
                )
                """
            )
            conn.execute(
                """
                DELETE FROM oauth_clients a
                WHERE coalesce(a.last_used_at, a.created_at)
                        < now() - make_interval(days => %s)
                  AND NOT EXISTS (
                    SELECT 1 FROM oauth_connections c WHERE c.client_id = a.id
                )
                """,
                (unused_client_days,),
            )
