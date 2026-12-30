"""Compares a query with the earlier ones of the chat."""

from collections.abc import Sequence

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

COUNT = "count"


def has_filter_of_earlier_figure(
    tree: exp.Expression,
    values: list[str],
    earlier: Sequence[str],
    dialect: str,
    *,
    names_rows: bool,
) -> bool:
    """Whether an earlier query filtered by one of these values for the same figure. A
    follow-up such as "only the top 2" is about that figure without naming it. A count
    whose rows the question names is not: "How many orders are there?" asks for all
    orders, also after "How many paid orders?"."""
    figures = _figures(tree)
    if figures == {COUNT} and names_rows:
        return False
    for sql in earlier:
        try:
            before = sqlglot.parse_one(sql, read=dialect)
        except (SqlglotError, RecursionError):
            continue
        used = {
            value.name
            for where in before.find_all(exp.Where, exp.Join)
            for value in where.find_all(exp.Literal, exp.National)
        }
        if figures and figures <= _figures(before) and used & set(values):
            return True
    return False


def _figures(tree: exp.Expression) -> set[str]:
    """The columns that are added up or averaged, and whether anything is counted."""
    found = set()
    for calculation in tree.find_all(exp.AggFunc):
        if isinstance(calculation, exp.Count):
            found.add(COUNT)
        else:
            found |= {each.name.lower() for each in calculation.find_all(exp.Column)}
    # The average of a subquery's revenue is still about the columns of the revenue.
    own_names = {alias.alias.lower() for alias in tree.find_all(exp.Alias)}
    return found - own_names
