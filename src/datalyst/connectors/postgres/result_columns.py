from typing import NamedTuple

import psycopg
from psycopg import generators
from psycopg.pq import ExecStatus
from psycopg.pq.abc import PGresult


class ResultColumn(NamedTuple):
    name: str
    type_number: int  # its oid in pg_type


def describe_columns(connection: psycopg.Connection, query: str) -> list[ResultColumn]:
    """The columns a query would give. The server only reads the query for this, it
    does not run it."""
    encoding = connection.info.encoding.replace("ascii", "utf-8")
    # Sent and awaited apart: the calls that do both stop every other thread of this
    # process, also those of an SSH tunnel that the answer has to come through.
    connection.pgconn.send_prepare(b"", query.encode(encoding))
    _wait_for_answer(connection, encoding)
    connection.pgconn.send_describe_prepared(b"")
    description = _wait_for_answer(connection, encoding)
    return [
        ResultColumn(
            name=(description.fname(position) or b"").decode(encoding),
            type_number=description.ftype(position),
        )
        for position in range(description.nfields)
    ]


def _wait_for_answer(connection: psycopg.Connection, encoding: str) -> PGresult:
    answer = connection.wait(generators.execute(connection.pgconn))[-1]
    if answer.status != ExecStatus.COMMAND_OK:
        raise psycopg.errors.error_from_result(answer, encoding)
    return answer
