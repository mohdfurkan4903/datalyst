"""Finds averages and totals that leave out values that are equal to another one."""

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from datalyst.catalog.query_tables.references import MONGODB


def dropped_values(sql: str, dialect: str = "postgres") -> str | None:
    """AVG(DISTINCT items) of orders with 1, 1 and 4 items is 2.5 instead of 2."""
    if dialect == MONGODB:
        return None
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
    except (SqlglotError, RecursionError):
        return None
    for figure in tree.find_all(exp.Avg, exp.Sum):
        if isinstance(figure.this, exp.Distinct):
            values = ", ".join(e.sql(dialect=dialect) for e in figure.this.expressions)
            name = figure.sql_name()
            return (
                f"{figure.sql(dialect=dialect)} uses equal values only once, so two "
                f"rows with the same {values} count as one. Write {name}({values}). If "
                "a join repeats rows, first calculate in a subquery with each row once. "
                "Only when the question asks for the different values themselves, "
                "return the same query."
            )
    return None
