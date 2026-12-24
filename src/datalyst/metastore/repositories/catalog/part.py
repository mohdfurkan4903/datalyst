from psycopg_pool import ConnectionPool


class CatalogPart:
    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool
