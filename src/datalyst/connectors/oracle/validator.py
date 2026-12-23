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
        root = sqlglot.parse_one(sql, read="oracle")
        for node in root.walk():
            if isinstance(node, exp.Dot):
                _check_package_call(node)
            elif isinstance(node, exp.Column | exp.Table):
                _check_names(node)
            elif isinstance(node, exp.Anonymous) and "@" in node.name:
                raise _linked()
            elif isinstance(node, exp.Parameter):
                # "f(1)@link", or a variable, which a query can't have.
                raise _linked()
            elif (
                isinstance(node, exp.Literal)
                and node.is_string
                and ("oradb:" in node.this.lower())
            ):
                # XMLTABLE('fn:collection("oradb:/SCHEMA/TABLE")') and the like
                # read a table named inside the string, in any schema the login
                # can reach, past the check that a query stays in the source.
                raise UnsafeQueryError(
                    "Reading database objects through an oradb: URI is not allowed."
                )
        return sql


def _check_package_call(node: exp.Dot) -> None:
    call = node.expression
    if not isinstance(call, exp.Func):
        return
    owner = [part.lower() for part in _parts(node.this)]
    if not owner:
        return  # a method of a value, such as an object column's
    package = owner[-1]
    name = (call.name if isinstance(call, exp.Anonymous) else call.sql_name()).lower()
    if package in SAFE_PACKAGES and name in SAFE_LOB_FUNCTIONS:
        return
    raise UnsafeQueryError(
        f"Forbidden function: {'.'.join([*owner, name])}(). Only built-in SQL "
        "functions are allowed, not PL/SQL packages."
    )


def _check_names(node: exp.Column | exp.Table) -> None:
    names = [
        part.name.lower() for part in node.parts if isinstance(part, exp.Expression)
    ]
    if any("@" in name for name in names):
        raise _linked()
    if isinstance(node, exp.Column):
        # A package function without arguments reads like a column.
        for name in names[:-1]:
            if name.startswith(FORBIDDEN_PREFIXES):
                raise UnsafeQueryError(f"Forbidden function: {'.'.join(names)}.")
        if len(names) > 1 and names[-1] in SEQUENCE_COLUMNS:
            raise UnsafeQueryError("Sequences are not allowed: NEXTVAL changes them.")


def _parts(node: exp.Expression) -> list[str]:
    if isinstance(node, exp.Identifier):
        return [node.name]
    if isinstance(node, exp.Column):
        return [part.name for part in node.parts]
    if isinstance(node, exp.Dot):
        left, right = _parts(node.this), _parts(node.expression)
        return [*left, *right] if left and right else []
    return []


def _linked() -> UnsafeQueryError:
    return UnsafeQueryError("Queries over a database link (name@link) are not allowed.")
