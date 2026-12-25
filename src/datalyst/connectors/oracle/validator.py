import sqlglot
from sqlglot import exp

from datalyst.connectors.validation import SelectOnlyValidator
from datalyst.core.exceptions import UnsafeQueryError

# Functions that open web addresses or files, or parse XML that can (external
# entities). All of these work inside an ordinary SELECT.
FORBIDDEN_FUNCTIONS = frozenset(
    {
        "httpuritype",
        "dburitype",
        "xdburitype",
        "urifactory",
        "sys_dburigen",
        "bfilename",
        "xmltype",
        "dbms_pipe",
        "sleep",
    }
)
FORBIDDEN_PREFIXES = ("dbms_", "utl_", "owa_", "apex_", "ctx_", "ords_")
# Oracle's own packages that only work on the values they are given.
SAFE_PACKAGES = frozenset({"dbms_lob"})
SAFE_LOB_FUNCTIONS = frozenset({"substr", "getlength", "instr", "compare"})
SEQUENCE_COLUMNS = frozenset({"nextval", "currval"})


class OracleQueryValidator(SelectOnlyValidator):
    """Besides refusing anything but a SELECT, refuses calls into PL/SQL
    packages: a function called from a query can write (in a transaction of its
    own), read files, wait, or reach other servers."""

    def __init__(self) -> None:
        super().__init__("oracle", FORBIDDEN_FUNCTIONS, FORBIDDEN_PREFIXES)

    def validate(self, query: str) -> str:
        sql = super().validate(query)
        for node in sqlglot.parse_one(sql, read="oracle").walk():
            _refuse_cursor(node)
            _refuse_database_link(node)
            _refuse_package_call(node)
            _refuse_package_or_sequence_column(node)
            _refuse_database_uri(node)
        return sql


def _refuse_cursor(node: exp.Expression) -> None:
    """CURSOR(SELECT ...) gives an open cursor instead of a value to show."""
    if isinstance(node, exp.Anonymous) and node.name.lower() == "cursor":
        raise UnsafeQueryError(
            "CURSOR(...) is not allowed: join the tables, or use a subquery that "
            "gives one value."
        )


def _refuse_database_link(node: exp.Expression) -> None:
    if isinstance(node, exp.Parameter):
        # "f(1)@link", or a variable, which a query can't have.
        names_a_link = True
    elif isinstance(node, exp.Anonymous):
        names_a_link = "@" in node.name
    elif isinstance(node, exp.Column | exp.Table):
        names_a_link = any("@" in name for name in _lower_names(node))
    else:
        names_a_link = False
    if names_a_link:
        raise UnsafeQueryError(
            "Queries over a database link (name@link) are not allowed."
        )


def _refuse_package_call(node: exp.Expression) -> None:
    if not isinstance(node, exp.Dot) or not isinstance(node.expression, exp.Func):
        return
    owner = [part.lower() for part in _owner_names(node.this)]
    if not owner:
        return  # a method of a value, such as an object column's
    call = node.expression
    name = (call.name if isinstance(call, exp.Anonymous) else call.sql_name()).lower()
    if owner[-1] in SAFE_PACKAGES and name in SAFE_LOB_FUNCTIONS:
        return
    raise UnsafeQueryError(
        f"Forbidden function: {'.'.join([*owner, name])}(). Only built-in SQL "
        "functions are allowed, not PL/SQL packages."
    )


def _refuse_package_or_sequence_column(node: exp.Expression) -> None:
    if not isinstance(node, exp.Column):
        return
    *owner, column = _lower_names(node)
    # A package function without arguments reads like a column.
    if any(name.startswith(FORBIDDEN_PREFIXES) for name in owner):
        raise UnsafeQueryError(f"Forbidden function: {'.'.join([*owner, column])}.")
    if owner and column in SEQUENCE_COLUMNS:
        raise UnsafeQueryError("Sequences are not allowed: NEXTVAL changes them.")


def _refuse_database_uri(node: exp.Expression) -> None:
    """XMLTABLE('fn:collection("oradb:/SCHEMA/TABLE")') and the like read a table
    named inside the string, in any schema the login can reach, past the check
    that a query stays in the source."""
    is_text = isinstance(node, exp.Literal) and node.is_string
    if is_text and "oradb:" in node.this.lower():
        raise UnsafeQueryError(
            "Reading database objects through an oradb: URI is not allowed."
        )


def _lower_names(node: exp.Column | exp.Table) -> list[str]:
    return [
        part.name.lower() for part in node.parts if isinstance(part, exp.Expression)
    ]


def _owner_names(node: exp.Expression) -> list[str]:
    """The names before the last dot of a call; none when it is made on a value."""
    if isinstance(node, exp.Identifier):
        return [node.name]
    if isinstance(node, exp.Column):
        return [part.name for part in node.parts]
    if isinstance(node, exp.Dot):
        left, right = _owner_names(node.this), _owner_names(node.expression)
        return [*left, *right] if left and right else []
    return []
