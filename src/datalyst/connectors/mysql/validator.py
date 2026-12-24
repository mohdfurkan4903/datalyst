import re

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

# What the server reads as one piece, so that a /*! inside a text or an ordinary
# comment is not mistaken for an executable comment. A piece that is never closed
# goes on to the end of the query. For MySQL, -- starts a comment only with a space
# or a control character after it: 1--1 is a calculation.
_QUOTED_OR_COMMENT = re.compile(
    r"""
      ' (?: \\. | '' | [^'\\] )* (?: ' | \\?\Z )      # a text
    | " (?: \\. | "" | [^"\\] )* (?: " | \\?\Z )      # a text
    | ` (?: `` | [^`] )* (?: ` | \Z )                 # a name
    | (?: --(?=[\x00-\x20\x7f]|\Z) | \# ) [^\n]*      # a comment to the line's end
    | (?P<executable_comment> /\*M?! )
    | /\* .*? (?: \*/ | \Z )                          # an ordinary comment
    """,
    re.VERBOSE | re.DOTALL,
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
        if _has_executable_comment(query):
            raise UnsafeQueryError(
                "MySQL conditional comments (/*! ... */) are not allowed. "
                "Write the query as plain SQL."
            )
        return super().validate(query)


def _has_executable_comment(query: str) -> bool:
    return any(
        piece["executable_comment"] for piece in _QUOTED_OR_COMMENT.finditer(query)
    )
