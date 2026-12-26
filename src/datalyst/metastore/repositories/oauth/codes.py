from collections.abc import Mapping
from datetime import timedelta

import psycopg

from datalyst.core.models import OAuthCode
from datalyst.metastore.repositories.oauth.connections import delete_connection
from datalyst.metastore.repositories.oauth.new_tokens import NewTokens, store_tokens
from datalyst.metastore.repositories.oauth.part import OAuthPart
from datalyst.metastore.repositories.tokens import token_hash


class Codes(OAuthPart):
    """The one-time codes that apps get when a user approves them."""

    def add_code(self, code: str, grant: OAuthCode, lifetime: timedelta) -> None:
        with self._pool.connection() as conn, conn.transaction():
            conn.execute(
                """
                INSERT INTO oauth_codes (
                    code_hash, client_id, user_id, user_version, redirect_uri,
                    code_challenge, expires_at
                ) VALUES (%s, %s, %s, %s, %s, %s, now() + %s)
                """,
                (
                    token_hash(code),
                    grant.client_id,
                    grant.user_id,
                    grant.user_version,
                    grant.redirect_uri,
                    grant.code_challenge,
                    lifetime,
                ),
            )
            conn.execute(
                "UPDATE oauth_clients SET last_used_at = now() WHERE id = %s",
                (grant.client_id,),
            )

    def code(self, code: str) -> OAuthCode | None:
        with self._pool.connection() as conn:
            row = conn.execute(
                """
                SELECT client_id, user_id, user_version, redirect_uri, code_challenge,
                       expires_at <= now() AS expired
                FROM oauth_codes WHERE code_hash = %s
                """,
                (token_hash(code),),
            ).fetchone()
        return OAuthCode(**row) if row else None

    def redeem_code(
        self, code: str, tokens: NewTokens, connection_lifetime: timedelta
    ) -> bool:
        """Exchange a code for tokens, once. A second use means the code leaked,
        so it also disconnects whoever used it first."""
        with self._pool.connection() as conn, conn.transaction():
            grant = conn.execute(
                "SELECT * FROM oauth_codes WHERE code_hash = %s FOR UPDATE",
                (token_hash(code),),
            ).fetchone()
            if grant is None:
                return False
            if grant["used_at"] is not None:
                delete_connection(conn, grant["connection_id"])
                return False
            connection_id = _replace_connection(conn, grant, connection_lifetime)
            conn.execute(
                "UPDATE oauth_codes SET used_at = now(), connection_id = %s "
                "WHERE code_hash = %s",
                (connection_id, token_hash(code)),
            )
            store_tokens(conn, connection_id, tokens)
        return True


def _replace_connection(
    conn: psycopg.Connection, grant: Mapping, lifetime: timedelta
) -> int:
    """Approving an app again replaces its earlier connection. Returns the new id."""
    conn.execute(
        "DELETE FROM oauth_connections WHERE client_id = %s AND user_id = %s",
        (grant["client_id"], grant["user_id"]),
    )
    return conn.execute(
        """
        INSERT INTO oauth_connections
            (client_id, user_id, user_version, redirect_uri, expires_at)
        VALUES (%s, %s, %s, %s, now() + %s) RETURNING id
        """,
        (
            grant["client_id"],
            grant["user_id"],
            grant["user_version"],
            grant["redirect_uri"],
            lifetime,
        ),
    ).fetchone()["id"]
