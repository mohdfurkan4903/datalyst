import sqlglot
from sqlglot import exp

from datalyst.connectors.validation import SelectOnlyValidator
from datalyst.core.exceptions import UnsafeQueryError

# Functions that read files or other servers, run commands, wait, or change
# state even inside a SELECT.
FORBIDDEN_FUNCTIONS = frozenset(
    {
        "openrowset",
        "opendatasource",
        "openquery",
        "openxml",
        "nextvaluefor",
        "next_value_for",
        "newsequentialid",
        "waitfor",
        "xp_cmdshell",
        "xp_dirtree",
        "xp_fileexist",
        "xp_regread",
        "fn_get_audit_file",
        "fn_xe_file_target_read_file",
        "fn_trace_gettable",
        "sp_executesql",
        "sp_oacreate",
        "sp_oamethod",
        "pwdencrypt",
        "pwdcompare",
    }
)
# Extended stored procedures and system procedures never belong in a query.
FORBIDDEN_PREFIXES = ("xp_", "sp_")


# Table hints that take or hold locks other sessions would wait on.
LOCKING_HINTS = frozenset(
    {
        "updlock",
        "xlock",
        "holdlock",
        "tablock",
        "tablockx",
        "paglock",
        "serializable",
        "repeatableread",
        "readcommittedlock",
    }
)


class SqlServerQueryValidator(SelectOnlyValidator):
    def __init__(self) -> None:
        super().__init__("tsql", FORBIDDEN_FUNCTIONS, FORBIDDEN_PREFIXES)

    def validate(self, query: str) -> str:
        sql = super().validate(query)
        root = sqlglot.parse_one(sql, read="tsql")
        for hint in root.find_all(exp.WithTableHint):
            for option in hint.expressions:
                if option.name.lower() in LOCKING_HINTS:
                    raise UnsafeQueryError(
                        f"Forbidden table hint: {option.name.upper()} takes locks."
                    )
        for table in root.find_all(exp.Table):
            if len(table.parts) > 3:
                # server.database.schema.table: a query on a linked server.
                raise UnsafeQueryError(
                    "Queries on linked servers (four-part names) are not allowed."
                )
        return sql
