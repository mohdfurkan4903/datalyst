import sqlglot
from sqlglot import exp

from datalyst.connectors.validation import SelectOnlyValidator
from datalyst.core.exceptions import UnsafeQueryError

# Table functions that only make up rows. All others read files, web addresses
# or other servers, run programs, or reach tables by pattern.
SAFE_TABLE_FUNCTIONS = frozenset(
    {
        "numbers",
        "numbers_mt",
        "zeros",
        "zeros_mt",
        "generateseries",
        "generate_series",
        "values",
    }
)
FORBIDDEN_FUNCTIONS = frozenset(
    {
        # Also reachable without FROM: "x IN url(...)", "file('...')".
        "file",
        "url",
        "s3",
        "gcs",
        "remote",
        "remotesecure",
        "cluster",
        "clusterallreplicas",
        "mysql",
        "postgresql",
        "mongodb",
        "redis",
        "sqlite",
        "odbc",
        "jdbc",
        "hdfs",
        "executable",
        "input",
        "merge",
        "sleep",
        "sleepeachrow",
        "catboostevaluate",
        "generateserialid",
        "getserversetting",
        "getmacro",
        "showcertificate",
        # Probes whether a column exists in any database on the server.
        "hascolumnintable",
    }
)
# addressToLine and the like read the server's own program; ai* functions send
# data to an AI service; joinGet* reads a Join table named by a string, in any
# database the login can reach, past the check on the query's own tables.
FORBIDDEN_PREFIXES = ("addressto", "filesystem", "ai", "joinget")


class ClickHouseQueryValidator(SelectOnlyValidator):
    """Besides refusing anything but a SELECT, refuses table functions that
    leave the database, and SETTINGS, which could lift the limits Datalyst sets."""

    def __init__(self) -> None:
        super().__init__("clickhouse", FORBIDDEN_FUNCTIONS, FORBIDDEN_PREFIXES)

    def validate(self, query: str) -> str:
        sql = super().validate(query)
        for node in sqlglot.parse_one(sql, read="clickhouse").walk():
            if isinstance(node, exp.Table):
                _check_table(node)
            if node.args.get("settings"):
                raise UnsafeQueryError("SETTINGS is not allowed in a query.")
            if isinstance(node, exp.Query) and node.args.get("format"):
                raise UnsafeQueryError("FORMAT is not allowed: leave it out.")
        return sql


def _check_table(node: exp.Table) -> None:
    source = node.this
    if isinstance(source, exp.Identifier):
        return
    if isinstance(source, exp.Func):
        name = source.name if isinstance(source, exp.Anonymous) else source.sql_name()
        if name.lower() in SAFE_TABLE_FUNCTIONS and not node.args.get("db"):
            return
        raise UnsafeQueryError(
            f"Forbidden table function: {name}(). Only tables and views can be read."
        )
    raise UnsafeQueryError("Only tables and views named in the query can be read.")
