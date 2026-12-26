from typing import Self

from psycopg_pool import ConnectionPool

from datalyst.core.exceptions import MetastoreError
from datalyst.metastore.migrator import migrate, pending_migrations
from datalyst.metastore.pool import create_pool
from datalyst.metastore.repositories import (
    AccessTokenRepository,
    AuditRepository,
    CatalogRepository,
    ConversationRepository,
    EmbeddingRepository,
    EndedSessionRepository,
    GroupRepository,
    HistoryRepository,
    JobRepository,
    KnowledgeRepository,
    MemoryRepository,
    OAuthRepository,
    SettingsRepository,
    SourceRepository,
    TraceRepository,
    UsageRepository,
    UserRepository,
    WrongPasswordRepository,
)
from datalyst.security.secrets import SecretBox


class Metastore:
    def __init__(self, pool: ConnectionPool, secrets: SecretBox | None = None) -> None:
        self.pool = pool
        self.secrets = secrets if secrets is not None else SecretBox.from_env()
        self.sources = SourceRepository(pool, self.secrets)
        self.reencrypted = 0  # sources encrypted by the last migrate()
        self.catalog = CatalogRepository(pool)
        self.jobs = JobRepository(pool)
        self.embeddings = EmbeddingRepository(pool)
        self.usage = UsageRepository(pool)
        self.knowledge = KnowledgeRepository(pool)
        self.users = UserRepository(pool)
        self.groups = GroupRepository(pool)
        self.history = HistoryRepository(pool)
        self.conversations = ConversationRepository(pool)
        self.memories = MemoryRepository(pool)
        self.settings = SettingsRepository(pool)
        self.traces = TraceRepository(pool)
        self.tokens = AccessTokenRepository(pool)
        self.oauth = OAuthRepository(pool)
        self.audit = AuditRepository(pool)
        self.ended_sessions = EndedSessionRepository(pool)
        self.wrong_passwords = WrongPasswordRepository(pool)

    @classmethod
    def connect(
        cls,
        url: str,
        *,
        min_size: int = 1,
        max_size: int = 10,
        secrets: SecretBox | None = None,
    ) -> Self:
        return cls(create_pool(url, min_size=min_size, max_size=max_size), secrets)

    def signing_key(self) -> str:
        """The random key, created by the first migration, that signs sign-ins."""
        with self.pool.connection() as conn:
            row = conn.execute("SELECT signing_key FROM instance").fetchone()
        if row is None:
            raise MetastoreError("The metastore is not set up; run: datalyst migrate")
        return row["signing_key"]

    def migrate(self) -> list[str]:
        """Create or upgrade the tables, then encrypt any secret stored before
        ``DATALYST_SECRET_KEY`` was set (or with an old key)."""
        applied = migrate(self.pool)
        self.reencrypted = self.sources.reencrypt()
        return applied

    def pending_migrations(self) -> list[str]:
        return pending_migrations(self.pool)

    def close(self) -> None:
        self.pool.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()
