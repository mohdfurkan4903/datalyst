from psycopg_pool import ConnectionPool

from datalyst.security.secrets import SecretBox


class SourcePart:
    def __init__(self, pool: ConnectionPool, secrets: SecretBox | None = None) -> None:
        self._pool = pool
        self._secrets = secrets or SecretBox()
