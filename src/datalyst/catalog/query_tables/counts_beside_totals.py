"""Finds the counts a query shows beside a total, and the filters that decide them."""

from collections.abc import Container

from sqlglot import exp


def counts_beside_totals(tree: exp.Expression) -> list[exp.Count]:
    """The counts in SELECT COUNT(*), SUM(total), also when they are calculated in
    subqueries. None with an average next to them: then the count belongs to the
    total, because people divide one by the other."""
    if not isinstance(tree, exp.Query):
        return []
    shown = [_calculated(column, tree) for column in tree.selects]
    counts = [column for column in shown if isinstance(column, exp.Count)]
    has_total = any(column.find(exp.Sum) for column in shown)
    has_average = any(column.find(exp.Avg, exp.Div) for column in shown)
    return counts if has_total and not has_average else []


def _calculated(column: exp.Expression, tree: exp.Expression) -> exp.Expression:
    """How the column is calculated, if a subquery does that. Counts that are added up,
    or shown as 0 when there are none, are counts too."""
    column = column.unalias()
    value = column
    while isinstance(value, exp.Coalesce | exp.Sum):
        value = value.this
    if isinstance(value, exp.Count):
        return value
    if not isinstance(value, exp.Column):
        return column
    for select in tree.find_all(exp.Select):
        for inner in select.expressions:
            is_calculation = inner.find(exp.AggFunc)
            if inner.alias.lower() == value.name.lower() and is_calculation:
                found = inner.unalias()
                is_passed_on = value is column or isinstance(found, exp.Count)
                return found if is_passed_on else column
    return column


def filters_read_by(count: exp.Count, tree: exp.Expression) -> set[int]:
    """The WHERE and JOIN parts that decide which rows are counted, by their id."""
    named = {cte.alias.lower(): cte.this for cte in tree.find_all(exp.CTE)}
    start = count.find_ancestor(exp.Select)
    # COUNT(c.id) counts rows of c, whatever else the query joins to them.
    counted = {column.table.lower() for column in count.find_all(exp.Column)} - {""}
    waiting = _read_by(start, named, only=counted)
    read = {id(start)}
    filters = set(_filters_of(start))
    while waiting:
        select = waiting.pop()
        if id(select) not in read:
            read.add(id(select))
            filters |= _filters_of(select)
            waiting += _read_by(select, named)
    return filters


def _read_by(
    select: exp.Select, named: dict[str, exp.Expression], only: Container[str] = ()
) -> list[exp.Select]:
    """The subqueries it reads from, or only those it calls by one of these names."""
    found: list[exp.Select] = []
    for source in [select.args.get("from_"), *(select.args.get("joins") or [])]:
        if source is None or (only and source.this.alias_or_name.lower() not in only):
            continue
        part = source.this
        query = part if isinstance(part, exp.Subquery) else named.get(part.name.lower())
        found += query.find_all(exp.Select) if query else []
    return found


def _filters_of(select: exp.Select) -> set[int]:
    parts = [select.args.get("where"), *(select.args.get("joins") or [])]
    return {id(part) for part in parts if part}
