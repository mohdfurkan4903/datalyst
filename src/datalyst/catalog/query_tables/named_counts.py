"""Counts of all rows that say by their name which rows they count."""

import re

from sqlglot import exp

from datalyst.catalog.query_tables.uniqueness import Source
from datalyst.core.models import Table


def table_it_is_named_after(
    calculation: exp.AggFunc, sources: dict[str, Source]
) -> str | None:
    """The table whose rows COUNT(*) AS order_count says it counts. After a join it
    counts the joined rows instead."""
    if not counts_all(calculation) or not isinstance(calculation.parent, exp.Alias):
        return None
    said = _singular_words(calculation.parent.alias)
    words = {
        name: _singular_words(source.name)
        for name, source in sources.items()
        if isinstance(source, Table)
    }
    named = [name for name in words if words[name] and words[name] <= said]
    # "order_item_count" is about order_items, not about orders.
    named = [
        name for name in named if not any(words[name] < words[one] for one in named)
    ]
    return named[0] if len(named) == 1 else None


def counts_all(calculation: exp.AggFunc) -> bool:
    return isinstance(calculation, exp.Count) and not calculation.find(exp.Column)


def _singular_words(name: str) -> set[str]:
    words = re.findall(r"[a-z]+", name.lower())
    return {re.sub(r"ies$", "y", word).removesuffix("s") for word in words}
