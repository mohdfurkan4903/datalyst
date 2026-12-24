import logging

from datalyst.connectors.mongodb.connection import MongoConnection
from datalyst.connectors.mongodb.documents import value_as_text
from datalyst.connectors.mongodb.errors import ERRORS
from datalyst.connectors.mongodb.reader import MongoReader
from datalyst.connectors.mongodb.unique_fields import (
    count_values_pipeline,
    possible_keys,
)
from datalyst.core.models import (
    ColumnRef,
    ColumnStats,
    Containment,
    Table,
    TableKind,
    TableRef,
    ValueCount,
)

logger = logging.getLogger(__name__)

# $sample picks at random only when it takes less than a twentieth.
SAMPLED_SHARE = 20
# Up to this size, fields that could be keys are counted to see if they are
# unique. Bigger collections rely on their unique indexes.
STATS_MAX_DOCUMENTS = 1_000_000
KEY_TYPES = ("integer", "text", "uuid")


class MongoStatistics:
    def __init__(self, connection: MongoConnection, reader: MongoReader) -> None:
        self._connection = connection
        self._reader = reader

    def column_stats(self, table: Table) -> list[ColumnStats]:
        """MongoDB keeps no statistics, and the sampled documents can't show
        whether a field of a big collection is unique, which is what makes links
        to it findable. A unique index says so; otherwise, fields that could be
        keys are counted, in collections that aren't too big."""
        # The profiler decides what a type is; imported here as it is the only
        # thing a connector needs from there.
        from datalyst.enrichment.profiler import type_family

        count = table.row_estimate
        if table.kind == TableKind.VIEW or not count:
            return []  # views aren't counted: each count runs the view
        names = {column.name for column in table.columns}
        indexed = self._reader.unique_indexed(table.ref) & names
        stats = [ColumnStats(column=name, distinct=float(count)) for name in indexed]
        if count > STATS_MAX_DOCUMENTS:
            return stats
        for path in possible_keys(table, lambda kind: type_family(kind) in KEY_TYPES):
            if path in indexed:
                continue
            try:
                counted = self._count_values(table.ref, path)
            except ERRORS as e:  # too slow: the sampled documents have to do
                reason = self._connection.explain(e)
                logger.info("No counts for %s: %s", table.qualified_name, reason)
                break
            if counted:
                stats.append(counted)
        return stats

    def _count_values(self, table: TableRef, path: str) -> ColumnStats | None:
        found = self._reader.aggregate(
            table.schema_name, table.name, count_values_pipeline(path)
        )
        [row] = list(found) or [None]
        if not row or not row["total"]:
            return None
        return ColumnStats(
            column=path,
            distinct=float(row["values"]),
            null_fraction=round(row["nulls"] / row["total"], 4),
        )

    def top_values(
        self, column: ColumnRef, limit: int, scan_rows: int
    ) -> list[ValueCount]:
        documents = self._reader.read(
            column.table,
            [
                *self._some_documents(column.table, scan_rows),
                *_values_at(column.column),
                {"$group": {"_id": "$v", "n": {"$sum": 1}}},
                {"$sort": {"n": -1, "_id": 1}},
                {"$limit": limit},
            ],
            f"read values of {column.qualified_name}",
        )
        return [
            ValueCount(value=value_as_text(one["_id"]), count=one["n"])
            for one in documents
        ]

    def containment(
        self, child: ColumnRef, parent: ColumnRef, sample_size: int
    ) -> Containment:
        action = f"compare {child.qualified_name} with {parent.qualified_name}"
        found = self._reader.read(
            child.table,
            [
                *self._some_documents(child.table, sample_size * 20),
                *_values_at(child.column),
                {"$group": {"_id": "$v"}},
                {"$limit": sample_size},
            ],
            action,
        )
        # 0 and '' are often written where there is no value.
        values = [one["_id"] for one in found if one["_id"] not in (0, "")]
        if not values:
            return Containment(sampled=0, matched=0)
        matched = self._reader.read(
            parent.table,
            [
                {"$match": {parent.column: {"$in": values}}},
                *_values_at(parent.column),
                {"$match": {"v": {"$in": values}}},
                {"$group": {"_id": "$v"}},
                {"$count": "n"},
            ],
            action,
        )
        return Containment(
            sampled=len(values), matched=matched[0]["n"] if matched else 0
        )

    def _some_documents(self, table: TableRef, size: int) -> list[dict]:
        """Stages that keep some documents from all over a big collection."""
        try:
            count = self._reader.count(table)
        except ERRORS:
            count = 0  # a view: not counted
        if count > size * SAMPLED_SHARE:
            return [{"$sample": {"size": size}}]
        return [{"$limit": size * SAMPLED_SHARE}]


def _values_at(path: str) -> list[dict]:
    """Stages giving each value at a path as ``v``, those inside lists too.
    Unwinding something that isn't a list leaves it as it is."""
    parts = path.split(".")
    steps = [".".join(parts[: i + 1]) for i in range(len(parts))]
    return [
        {"$project": {"_id": 1 if parts[0] == "_id" else 0, path: 1}},
        *({"$unwind": f"${step}"} for step in steps),
        {"$project": {"_id": 0, "v": f"${path}"}},
        {"$match": {"v": {"$ne": None}}},
    ]
