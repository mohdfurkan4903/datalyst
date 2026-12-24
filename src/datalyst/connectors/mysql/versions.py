"""What differs between MySQL and MariaDB, which speaks the same protocol."""


def is_mariadb(server_version: str) -> bool:
    return "mariadb" in server_version.lower()


def product_name(server_version: str) -> str:
    return "MariaDB" if is_mariadb(server_version) else "MySQL"


def timeout_sql(server_version: str, timeout_ms: int) -> str:
    """The per-query time limit: MySQL counts milliseconds in
    ``max_execution_time``; MariaDB counts seconds in ``max_statement_time``."""
    if is_mariadb(server_version):
        return f"SET SESSION max_statement_time = {timeout_ms / 1000:.3f}"
    return f"SET SESSION max_execution_time = {int(timeout_ms)}"
