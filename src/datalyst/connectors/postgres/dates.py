"""Dates Postgres can hold and Python cannot: "infinity", years BC and years after
9999. They are kept as the text Postgres shows instead of failing the query."""

import psycopg
from psycopg.types.datetime import DateLoader, TimestampLoader, TimestamptzLoader


class _KeepsText:
    def load(self, data):
        try:
            return super().load(data)
        except psycopg.DataError:
            return bytes(data).decode()


class _Date(_KeepsText, DateLoader):
    pass


class _Timestamp(_KeepsText, TimestampLoader):
    pass


class _Timestamptz(_KeepsText, TimestamptzLoader):
    pass


def keep_odd_dates(conn: psycopg.Connection) -> None:
    conn.adapters.register_loader("date", _Date)
    conn.adapters.register_loader("timestamp", _Timestamp)
    conn.adapters.register_loader("timestamptz", _Timestamptz)
