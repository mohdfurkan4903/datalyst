import builtins
from datetime import timedelta

from psycopg import Connection
from psycopg_pool import ConnectionPool

from datalyst.core.exceptions import NotFoundError
from datalyst.core.models import AppConnection, OAuthClient, OAuthCode
from datalyst.metastore.repositories.tokens import token_hash

_CONNECTION = """
SELECT c.id, c.client_id, a.name AS app_name, a.redirect_uris, c.user_id,
       u.email AS user_email, c.user_version, c.created_at, c.expires_at,
       c.last_used_at
FROM oauth_connections c
JOIN oauth_clients a ON a.id = c.client_id
JOIN users u ON u.id = c.user_id
"""


class OAuthRepository:
    """Apps, approvals, codes and tokens. Every secret is stored as a hash."""

    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    # Apps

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

    # Codes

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
        self,
        code: str,
        access: str,
        refresh: str,
        access_lifetime: timedelta,
        refresh_lifetime: timedelta,
        connection_lifetime: timedelta,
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
                conn.execute(
                    "DELETE FROM oauth_connections WHERE id = %s",
                    (grant["connection_id"],),
                )
                return False
            # Approving an app again replaces its earlier connection.
            conn.execute(
                "DELETE FROM oauth_connections WHERE client_id = %s AND user_id = %s",
                (grant["client_id"], grant["user_id"]),
            )
            connection_id = conn.execute(
                """
                INSERT INTO oauth_connections (client_id, user_id, user_version, expires_at)
                VALUES (%s, %s, %s, now() + %s) RETURNING id
                """,
                (
                    grant["client_id"],
                    grant["user_id"],
                    grant["user_version"],
                    connection_lifetime,
                ),
            ).fetchone()["id"]
            conn.execute(
                "UPDATE oauth_codes SET used_at = now(), connection_id = %s "
                "WHERE code_hash = %s",
                (connection_id, token_hash(code)),
            )
            _issue(
                conn, connection_id, access, refresh, access_lifetime, refresh_lifetime
            )
        return True

    # Tokens

    def rotate(
        self,
        refresh: str,
        new_access: str,
        new_refresh: str,
        access_lifetime: timedelta,
        refresh_lifetime: timedelta,
        grace: timedelta,
    ) -> bool:
        """Exchange a refresh token for new tokens. An exchanged one is accepted
        again within ``grace`` (a retry, or two requests at once); later it was
        stolen from one side or the other, so the app is disconnected."""
        with self._pool.connection() as conn, conn.transaction():
            # The connection first, so parallel exchanges wait for each other.
            row = conn.execute(
                """
                SELECT c.id FROM oauth_connections c
                WHERE c.id = (SELECT connection_id FROM oauth_tokens
                              WHERE token_hash = %s AND kind = 'refresh')
                FOR UPDATE
                """,
                (token_hash(refresh),),
            ).fetchone()
            if row is None:
                return False
            token = conn.execute(
                """
                SELECT expires_at <= now() AS expired,
                       replaced_at < now() - %s AS reused
                FROM oauth_tokens WHERE token_hash = %s
                """,
                (grace, token_hash(refresh)),
            ).fetchone()
            if token is None or token["expired"]:
                return False
            if token["reused"]:
                conn.execute(
                    "DELETE FROM oauth_connections WHERE id = %s", (row["id"],)
                )
                return False
            conn.execute(
                "UPDATE oauth_tokens SET replaced_at = coalesce(replaced_at, now()) "
                "WHERE token_hash = %s",
                (token_hash(refresh),),
            )
            conn.execute(
                "DELETE FROM oauth_tokens WHERE connection_id = %s AND expires_at <= now()",
                (row["id"],),
            )
            _issue(
                conn,
                row["id"],
                new_access,
                new_refresh,
                access_lifetime,
                refresh_lifetime,
            )
        return True

    def connection_of(
        self, token: str, kind: str | None = None
    ) -> AppConnection | None:
        """The connection a live token belongs to."""
        with self._pool.connection() as conn:
            row = conn.execute(
                _CONNECTION
                + """
                JOIN oauth_tokens t ON t.connection_id = c.id
                WHERE t.token_hash = %(hash)s AND t.expires_at > now()
                  AND c.expires_at > now()
                  AND (%(kind)s::text IS NULL OR t.kind = %(kind)s)
                """,
                {"hash": token_hash(token), "kind": kind},
            ).fetchone()
        return AppConnection(**row) if row else None

    # Connections

    def connections(self, user_id: int | None = None) -> builtins.list[AppConnection]:
        """A user's connected apps, or everyone's when ``user_id`` is None."""
        with self._pool.connection() as conn:
            rows = conn.execute(
                _CONNECTION
                + """
                WHERE (%(user)s::bigint IS NULL OR c.user_id = %(user)s)
                  AND c.expires_at > now() AND c.user_version = u.token_version
                  AND EXISTS (SELECT 1 FROM oauth_tokens t
                              WHERE t.connection_id = c.id AND t.expires_at > now())
                ORDER BY c.created_at DESC, c.id DESC
                """,
                {"user": user_id},
            ).fetchall()
        return [AppConnection(**row) for row in rows]

    def connection(self, connection_id: int) -> AppConnection:
        with self._pool.connection() as conn:
            row = conn.execute(
                _CONNECTION + "WHERE c.id = %s", (connection_id,)
            ).fetchone()
        if row is None:
            raise NotFoundError(f"Connected app {connection_id} does not exist.")
        return AppConnection(**row)

    def disconnect(self, connection_id: int) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                "DELETE FROM oauth_connections WHERE id = %s", (connection_id,)
            )

    def touch(self, connection_id: int) -> None:
        """Note that an app was used; at most once a minute to spare writes."""
        with self._pool.connection() as conn:
            conn.execute(
                """
                UPDATE oauth_connections SET last_used_at = now()
                WHERE id = %s AND (
                    last_used_at IS NULL OR last_used_at < now() - interval '1 minute'
                )
                """,
                (connection_id,),
            )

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


def _issue(
    conn: Connection,
    connection_id: int,
    access: str,
    refresh: str,
    access_lifetime: timedelta,
    refresh_lifetime: timedelta,
) -> None:
    for token, kind, lifetime in (
        (access, "access", access_lifetime),
        (refresh, "refresh", refresh_lifetime),
    ):
        conn.execute(
            """
            INSERT INTO oauth_tokens (token_hash, connection_id, kind, expires_at)
            SELECT %s, id, %s, least(now() + %s, expires_at)
            FROM oauth_connections WHERE id = %s
            """,
            (token_hash(token), kind, lifetime, connection_id),
        )
