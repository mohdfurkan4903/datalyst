from collections.abc import Iterator

from sqlglot import exp


def calculations(select: exp.Select) -> Iterator[exp.AggFunc]:
    parts = [*select.expressions, select.args.get("having"), select.args.get("order")]
    for part in filter(None, parts):
        for found in in_this_query(part, exp.Avg, exp.Sum, exp.Count):
            counted_once = isinstance(found.this, exp.Distinct)
            if not counted_once and not isinstance(found.parent, exp.Window):
                yield found


def values_of(calculation: exp.AggFunc) -> Iterator[exp.Column]:
    """The columns it adds up or counts, without those that only decide which rows."""
    for node in calculation.walk(prune=lambda node: isinstance(node, exp.Predicate)):
        is_condition = isinstance(node.parent, exp.If | exp.Case) and (
            node.arg_key == "this"
        )
        if isinstance(node, exp.Column) and not is_condition:
            yield node


def in_this_query(part: exp.Expression, *kinds: type) -> Iterator[exp.Expression]:
    """The expressions of these kinds, without those of the subqueries inside."""
    for node in part.walk(prune=lambda node: isinstance(node, exp.Query)):
        if isinstance(node, kinds):
            yield node
