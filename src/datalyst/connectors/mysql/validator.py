from datalyst.connectors.validation import SelectOnlyValidator
from datalyst.core.exceptions import UnsafeQueryError

# Functions that block, take locks, read server files or run host commands.
FORBIDDEN_FUNCTIONS = frozenset(
    {
        "sleep",
        "benchmark",
        "load_file",
        "get_lock",
        "release_lock",
        "release_all_locks",
        "is_free_lock",
        "is_used_lock",
        "master_pos_wait",
        "source_pos_wait",
        "wait_for_executed_gtid_set",
        "wait_until_sql_thread_after_gtids",
        "sys_eval",
        "sys_exec",
        "set_config",
    }
)


class MySQLQueryValidator(SelectOnlyValidator):
    def __init__(self) -> None:
        super().__init__("mysql", FORBIDDEN_FUNCTIONS)

    def validate(self, query: str) -> str:
        # MySQL and MariaDB run the text inside /*! ... */ and /*M! ... */
        # comments, but sqlglot (which the base validator parses with) drops it.
        # So anything hidden there, such as a UNION onto another database or
        # LOAD_FILE, never reaches the checks below. Refuse these comments:
        # an ordinary analytics query never needs them.
        if _executable_comment(query):
            raise UnsafeQueryError(
                "MySQL conditional comments (/*! ... */) are not allowed. "
                "Write the query as plain SQL."
            )
        return super().validate(query)


def _executable_comment(sql: str) -> bool:
    """True if a MySQL/MariaDB executable comment opens outside a string,
    quoted identifier or ordinary comment. The scan mirrors how the server
    reads the text, so a ``/*!`` inside a literal or a plain ``/* */`` comment
    (which the server does not execute) is not mistaken for one."""
    i, n = 0, len(sql)
    while i < n:
        c = sql[i]
        if c in "'\"`":
            i = _skip_quoted(sql, i, c)
        elif sql.startswith("--", i) or c == "#":
            newline = sql.find("\n", i)
            i = n if newline == -1 else newline + 1
        elif sql.startswith("/*", i):
            if sql.startswith("/*!", i) or sql.startswith("/*M!", i):
                return True
            end = sql.find("*/", i + 2)
            i = n if end == -1 else end + 2
        else:
            i += 1
    return False


def _skip_quoted(sql: str, start: int, quote: str) -> int:
    """The index just past a string literal or `backtick` identifier, handling
    a doubled quote, and the backslash escapes MySQL allows in strings."""
    i, n = start + 1, len(sql)
    while i < n:
        if sql[i] == "\\" and quote != "`":
            i += 2
        elif sql[i] == quote:
            if i + 1 < n and sql[i + 1] == quote:
                i += 2
            else:
                return i + 1
        else:
            i += 1
    return n
