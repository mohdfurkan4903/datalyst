import sqlite3
from collections.abc import Collection, Mapping

from datalyst.connectors.sqlite.column_types import read_column_types
from datalyst.connectors.sqlite.foreign_keys import read_foreign_keys
from datalyst.connectors.sqlite.relations import (
    SCHEMA,
    Relation,
    fingerprint,
    read_relations,
)
from datalyst.connectors.sqlite.row_estimates import estimate_rows
from datalyst.core.models import Column, Table, TableFingerprint


def read_fingerprints(conn: sqlite3.Connection, version: str) -> list[TableFingerprint]:
    """All of them change when the ``version`` does."""
    return [
        TableFingerprint(
            table=relation.ref,
            kind=relation.kind,
            fingerprint=fingerprint(relation, version),
            row_estimate=estimate_rows(conn, relation),
        )
        for relation in read_relations(conn)
    ]


def read_tables(
    conn: sqlite3.Connection, wanted_names: Collection[str] | None
) -> list[Table]:
    """All tables if none are named."""
    relations = read_relations(conn)
    by_name = {relation.name.lower(): relation for relation in relations}
    return [
        _read_table(conn, relation, by_name)
        for relation in relations
        if wanted_names is None or relation.name in wanted_names
    ]


def _read_table(
    conn: sqlite3.Connection, relation: Relation, by_name: Mapping[str, Relation]
) -> Table:
    types = read_column_types(conn, relation)
    return Table(
        schema_name=SCHEMA,
        name=relation.name,
        kind=relation.kind,
        row_estimate=estimate_rows(conn, relation),
        columns=[
            Column(
                name=column.name,
                data_type=data_type,
                nullable=not column.is_required and not column.key_position,
            )
            for column, data_type in zip(relation.columns, types, strict=True)
        ],
        primary_key=relation.primary_key,
        foreign_keys=read_foreign_keys(conn, relation, by_name),
    )
