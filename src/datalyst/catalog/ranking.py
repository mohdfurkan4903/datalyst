from collections import defaultdict
from collections.abc import Sequence

from datalyst.core.models import DataSchema, Table

FUSION_K = 60


def fuse(
    rankings: Sequence[Sequence[str]], k: int = FUSION_K
) -> list[tuple[str, float]]:
    """One ranking of several, with scores: reciprocal rank fusion. The higher ``k``,
    the less the first places count over the later ones."""
    scores: dict[str, float] = defaultdict(float)
    for ranking in rankings:
        for place, name in enumerate(dict.fromkeys(ranking), start=1):
            scores[name] += 1 / (k + place)
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))


def central_first(schema: DataSchema, names: set[str]) -> list[str]:
    """Tables most joined to (customers, orders), then the biggest, first."""
    links: dict[str, int] = defaultdict(int)
    for table in schema.tables:
        for key in table.foreign_keys:
            links[key.references_table] += 1
            links[table.qualified_name] += 1

    def importance(table: Table) -> tuple[int, int, str]:
        return -links[table.qualified_name], -(table.row_estimate or 0), table.name

    tables = [table for table in schema.tables if table.qualified_name in names]
    return [table.qualified_name for table in sorted(tables, key=importance)]
