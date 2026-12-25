import re

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.tokens import Token, TokenType

from datalyst.connectors.validation import SelectOnlyValidator
from datalyst.core.exceptions import UnsafeQueryError

# Whole families are blocked, because naming functions one by one always misses
# some: server administration and files (pg_*), large objects (lo_*), remote
# databases (dblink*), and the *_to_xml functions, which run a query or read a
# table passed in as a string and so get around the check that a query only
# uses the source's tables. crosstab* (tablefunc) does the same.
FORBIDDEN_PREFIXES = (
    "pg_",
    "lo_",
    "dblink",
    "crosstab",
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
        # Run a query given as a string, so the table it reads is hidden from
        # the check that a query only touches the source's own tables.
        "connectby",
        "ts_stat",
        "ts_rewrite",
    }
)
# Harmless pg_ functions an analytical query may use.
ALLOWED_FUNCTIONS = frozenset({"pg_typeof", "pg_size_pretty"})

# System catalogs expose every database on the server and stored password
# hashes. An ordinary question never reads them; a raw query must not either.
SYSTEM_SCHEMAS = frozenset({"pg_catalog", "information_schema"})

# U&"..." spells a name with character codes. sqlglot takes it for a column "u" and an
# "&", and so wouldn't see which function or table it names.
_ESCAPED_NAME_PREFIX = re.compile(r"\d*u", re.IGNORECASE)


class PostgresQueryValidator(SelectOnlyValidator):
    def __init__(self, dialect: str = "postgres") -> None:
        super().__init__(
            dialect, FORBIDDEN_FUNCTIONS, FORBIDDEN_PREFIXES, ALLOWED_FUNCTIONS
        )

    def validate(self, query: str) -> str:
        _refuse_escaped_names(query, self._dialect)
        sql = super().validate(query)
        root = sqlglot.parse_one(sql, read=self._dialect)
        for table in root.find_all(exp.Table):
            _refuse_system_catalog(table)
        return sql


def _refuse_escaped_names(query: str, dialect: str) -> None:
    try:
        tokens = sqlglot.tokenize(query, read=dialect)
    except SqlglotError:
        return  # the query can't be parsed either, and is refused for that
    for prefix, ampersand, name in zip(tokens, tokens[1:], tokens[2:], strict=False):
        if (
            _ESCAPED_NAME_PREFIX.fullmatch(prefix.text)
            and ampersand.token_type is TokenType.AMP
            and name.token_type is TokenType.IDENTIFIER
            and _touch(prefix, ampersand)
            and _touch(ampersand, name)
        ):
            raise UnsafeQueryError(
                'Names written with character codes (U&"...") are not allowed. '
                "Write the name itself."
            )


def _touch(first: Token, second: Token) -> bool:
    return first.end + 1 == second.start


def _refuse_system_catalog(table: exp.Table) -> None:
    if not isinstance(table.this, exp.Identifier):
        return
    # A pg_ name (even dressed up as a CTE) and the system schemas reach
    # the catalog; a real user table is not named this way.
    has_system_name = table.name.lower().startswith("pg_")
    if has_system_name or table.db.lower() in SYSTEM_SCHEMAS:
        raise UnsafeQueryError(
            f'Reading the system catalog ("{table.name}") is not allowed.'
        )
