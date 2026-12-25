from dataclasses import dataclass, field
from datetime import timedelta

import psycopg

from datalyst.metastore.repositories.tokens import token_hash


@dataclass(frozen=True)
class NewTokens:
    """What an app gets for a code or for an earlier refresh token."""

    access: str = field(repr=False)
    refresh: str = field(repr=False)
    access_lifetime: timedelta
    refresh_lifetime: timedelta


def store_tokens(
    conn: psycopg.Connection, connection_id: int, tokens: NewTokens
) -> None:
    """Neither token outlives the connection."""
    for token, kind, lifetime in (
        (tokens.access, "access", tokens.access_lifetime),
        (tokens.refresh, "refresh", tokens.refresh_lifetime),
    ):
        conn.execute(
            """
            INSERT INTO oauth_tokens (token_hash, connection_id, kind, expires_at)
            SELECT %s, id, %s, least(now() + %s, expires_at)
            FROM oauth_connections WHERE id = %s
            """,
            (token_hash(token), kind, lifetime, connection_id),
        )
