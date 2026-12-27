"""Finds the counts a query shows beside a total, and the filters that decide them."""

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
    """How the column is calculated, if a subquery does that."""
    column = column.unalias()
    if not isinstance(column, exp.Column):
        return column
    for select in tree.find_all(exp.Select):
        for inner in select.expressions:
            is_calculation = inner.find(exp.AggFunc)
            if inner.alias.lower() == column.name.lower() and is_calculation:
                return inner.unalias()
    return column


def filters_read_by(count: exp.Count, tree: exp.Expression) -> set[int]:
    """The WHERE and JOIN parts that decide which rows are counted, by their id."""
    named = {cte.alias.lower(): cte.this for cte in tree.find_all(exp.CTE)}
    waiting, read = [count.find_ancestor(exp.Select)], set()
    filters = set()
    while waiting:
        select = waiting.pop()
        if select is None or id(select) in read:
            continue
        read.add(id(select))
        filters |= {id(part) for part in _filters_of(select)}
        sources = [select.args.get("from_"), *(select.args.get("joins") or [])]
        for source in filter(None, sources):
            if isinstance(source.this, exp.Subquery):
                waiting += source.this.find_all(exp.Select)
            else:
                waiting.append(named.get(source.this.name.lower()))
    return filters


def _filters_of(select: exp.Select) -> list[exp.Expression]:
    where = select.args.get("where")
    return [part for part in (where, *(select.args.get("joins") or [])) if part]
