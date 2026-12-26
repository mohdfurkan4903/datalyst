"""Dates and intervals Postgres can hold and Python cannot: "infinity", years BC and
years after 9999, the time 24:00, and months, whose length differs. They are kept as the text Postgres
shows instead of failing the query, or of turning "1 month 3 days" into 33 days."""

import re

import psycopg
from psycopg.types.datetime import (
    DateLoader,
    IntervalLoader,
    TimeLoader,
    TimestampLoader,
    TimestamptzLoader,
    TimetzLoader,
)

_MONTHS = re.compile(r"\bmon(s?)\b")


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


class _Time(_KeepsText, TimeLoader):
    pass


class _Timetz(_KeepsText, TimetzLoader):
    pass


class _Interval(IntervalLoader):
    def load(self, data):
        text = bytes(data).decode()
        if "mon" in text or "year" in text:
            return _MONTHS.sub(r"month\1", text)
        try:
            return super().load(data)
        except (psycopg.DataError, NotImplementedError):  # "infinity", other styles
            return text


def keep_odd_dates(conn: psycopg.Connection) -> None:
    conn.adapters.register_loader("date", _Date)
    conn.adapters.register_loader("timestamp", _Timestamp)
    conn.adapters.register_loader("timestamptz", _Timestamptz)
    conn.adapters.register_loader("time", _Time)
    conn.adapters.register_loader("timetz", _Timetz)
    conn.adapters.register_loader("interval", _Interval)
