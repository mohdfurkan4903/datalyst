from datetime import timedelta
from typing import Literal

import psycopg

from datalyst.core.models import AppConnection
from datalyst.metastore.repositories.oauth.connections import (
    SELECT_CONNECTIONS,
    delete_connection,
)
from datalyst.metastore.repositories.oauth.new_tokens import NewTokens, store_tokens
from datalyst.metastore.repositories.oauth.part import OAuthPart
from datalyst.metastore.repositories.tokens import token_hash


class Tokens(OAuthPart):
    """The access and refresh tokens of connected apps."""

    def connection_of(
        self, token: str, kind: Literal["access", "refresh"] | None = None
    ) -> AppConnection | None:
        """The connection a live token belongs to."""
        with self._pool.connection() as conn:
            row = conn.execute(
                SELECT_CONNECTIONS
                + """
                JOIN oauth_tokens t ON t.connection_id = c.id
                WHERE t.token_hash = %(hash)s AND t.expires_at > now()
                  AND c.expires_at > now()
                  AND (%(kind)s::text IS NULL OR t.kind = %(kind)s)
                """,
                {"hash": token_hash(token), "kind": kind},
            ).fetchone()
        return AppConnection(**row) if row else None

    def rotate(self, refresh: str, tokens: NewTokens, grace: timedelta) -> bool:
        """Exchange a refresh token for new tokens. An exchanged one is accepted
        again within ``grace`` (a retry, or two requests at once); later it was
        stolen from one side or the other, so the app is disconnected."""
        with self._pool.connection() as conn, conn.transaction():
            # The connection first, so parallel exchanges wait for each other.
            connection_id = _lock_connection(conn, refresh)
            if connection_id is None:
                return False
            refresh_token = conn.execute(
                """
                SELECT expires_at <= now() AS expired,
                       replaced_at < now() - %s AS reused
                FROM oauth_tokens WHERE token_hash = %s
                """,
                (grace, token_hash(refresh)),
            ).fetchone()
            if refresh_token is None or refresh_token["expired"]:
                return False
            if refresh_token["reused"]:
                delete_connection(conn, connection_id)
                return False
            conn.execute(
                "UPDATE oauth_tokens SET replaced_at = coalesce(replaced_at, now()) "
                "WHERE token_hash = %s",
                (token_hash(refresh),),
            )
            conn.execute(
                "DELETE FROM oauth_tokens WHERE connection_id = %s AND expires_at <= now()",
                (connection_id,),
            )
            store_tokens(conn, connection_id, tokens)
        return True


def _lock_connection(conn: psycopg.Connection, refresh: str) -> int | None:
    row = conn.execute(
        """
        SELECT c.id FROM oauth_connections c
        WHERE c.id = (SELECT connection_id FROM oauth_tokens
                      WHERE token_hash = %s AND kind = 'refresh')
        FOR UPDATE
        """,
        (token_hash(refresh),),
    ).fetchone()
    return row["id"] if row else None
