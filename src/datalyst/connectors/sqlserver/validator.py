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
# Extended stored procedures and system procedures never belong in a query, and
# neither do the fn_/dm_ system functions (fn_dblog reads the transaction log,
# dm_os_enumerate_filesystem lists the server's files, and so on).
FORBIDDEN_PREFIXES = ("xp_", "sp_", "fn_", "dm_")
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
    def __init__(self, database: str | None = None) -> None:
        super().__init__("tsql", FORBIDDEN_FUNCTIONS, FORBIDDEN_PREFIXES)
        # The connected database. A three-part name may name it (that is just a
        # fully-qualified reference), but not any other database on the server.
        self._database = (database or "").lower()

    def validate(self, query: str) -> str:
        sql = super().validate(query)
        root = sqlglot.parse_one(sql, read="tsql")
        _refuse_locking_hints(root)
        for table in root.find_all(exp.Table):
            self._refuse_table_elsewhere(table)
        return sql

    def _refuse_table_elsewhere(self, table: exp.Table) -> None:
        if len(table.parts) > 3:
            # server.database.schema.table: a query on a linked server.
            raise UnsafeQueryError(
                "Queries on linked servers (four-part names) are not allowed."
            )
        if table.catalog and table.catalog.lower() != self._database:
            # database.schema.table reaches another database on the server,
            # past the check that a query stays within the source. A name
            # that spells out the connected database itself is fine.
            raise UnsafeQueryError(
                "Queries on another database (a database-qualified name) are "
                "not allowed. Use the connected database only."
            )
        if (table.db or "").lower() == "sys" and isinstance(table.this, exp.Identifier):
            # sys.sql_logins holds password hashes; the sys views expose the
            # whole instance. A question never reads them.
            raise UnsafeQueryError(
                f'Reading the system catalog ("{table.name}") is not allowed.'
            )


def _refuse_locking_hints(root: exp.Expression) -> None:
    for hint in root.find_all(exp.WithTableHint):
        for option in hint.expressions:
            if option.name.lower() in LOCKING_HINTS:
                raise UnsafeQueryError(
                    f"Forbidden table hint: {option.name.upper()} takes locks."
                )
