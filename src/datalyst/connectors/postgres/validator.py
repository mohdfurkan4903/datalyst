from datalyst.connectors.validation import SelectOnlyValidator

# Whole families are blocked, because naming functions one by one always misses
# some: server administration and files (pg_*), large objects (lo_*), remote
# databases (dblink*), and the *_to_xml functions, which run a query or read a
# table passed in as a string and so get around the check that a query only
# uses the source's tables.
FORBIDDEN_PREFIXES = (
    "pg_",
    "lo_",
    "dblink",
    "query_to_xml",
    "cursor_to_xml",
    "table_to_xml",
    "schema_to_xml",
    "database_to_xml",
)
FORBIDDEN_FUNCTIONS = frozenset(
    {
        "set_config",
        "current_setting",
        "nextval",
        "setval",
        "txid_current",
        "loread",
        "lowrite",
        "inet_server_addr",
        "inet_server_port",
    }
)
# Harmless pg_ functions an analytical query may use.
ALLOWED_FUNCTIONS = frozenset({"pg_typeof", "pg_size_pretty"})


class PostgresQueryValidator(SelectOnlyValidator):
    def __init__(self, dialect: str = "postgres") -> None:
        super().__init__(
            dialect, FORBIDDEN_FUNCTIONS, FORBIDDEN_PREFIXES, ALLOWED_FUNCTIONS
        )
