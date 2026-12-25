from collections import defaultdict, deque

from datalyst.core.models import DataSchema


class ForeignKeyGraph:
    """Which tables of a schema can be joined, by their foreign keys."""

    def __init__(self, schema: DataSchema) -> None:
        self._parents: dict[str, list[str]] = defaultdict(list)
        self._neighbours: dict[str, set[str]] = defaultdict(set)
        known = {table.qualified_name for table in schema.tables}
        for table in schema.tables:
            for key in table.foreign_keys:
                if key.references_table in known:
                    self._link(table.qualified_name, key.references_table)

    def _link(self, child: str, parent: str) -> None:
        self._parents[child].append(parent)
        self._neighbours[child].add(parent)
        self._neighbours[parent].add(child)

    def connect(self, tables: list[str], limit: int, max_hops: int) -> list[str]:
        """The tables, each followed by those needed to join it to the ones before,
        and then the tables they refer to; ``limit`` in all."""
        connected: dict[str, None] = {}

        def add(names: list[str]) -> None:
            for name in names:
                if len(connected) < limit:
                    connected.setdefault(name)

        for table in tables:
            if table not in connected:
                add([table, *self._between(table, set(connected), max_hops)])
        for table in list(connected):
            add(self._parents.get(table, []))
        return list(connected)

    def _between(self, start: str, targets: set[str], max_hops: int) -> list[str]:
        """The tables on the shortest way from ``start`` to any of the targets, the
        one next to the target first. Empty if there is no way or none is needed."""
        if not targets or start in targets:
            return []
        came_from: dict[str, str | None] = {start: None}
        to_visit = deque([(start, 0)])
        while to_visit:
            table, hops = to_visit.popleft()
            if hops == max_hops:
                continue
            for neighbour in sorted(self._neighbours.get(table, ())):
                if neighbour in came_from:
                    continue
                came_from[neighbour] = table
                if neighbour in targets:
                    return _way_back(came_from, neighbour)
                to_visit.append((neighbour, hops + 1))
        return []


def _way_back(came_from: dict[str, str | None], end: str) -> list[str]:
    """The tables passed on the way, without the first and the last."""
    way = []
    table = came_from[end]
    while table is not None and came_from[table] is not None:
        way.append(table)
        table = came_from[table]
    return way
