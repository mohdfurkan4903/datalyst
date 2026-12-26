"""What the log says about background jobs."""

import logging
from types import SimpleNamespace

from datalyst.cli.logs import _config, server_log_config
from datalyst.core.exceptions import DatabaseUnreachableError, NotFoundError
from datalyst.core.models import JobStatus
from datalyst.sync.failures import record_failure

JOB = SimpleNamespace(
    id=7, kind="describe_table", target="public.orders", source_id=3, attempts=1
)


def _failure(caplog, error, source=None):
    def get(source_id):
        if source is None:
            raise NotFoundError("gone")
        return SimpleNamespace(name=source)

    metastore = SimpleNamespace(
        jobs=SimpleNamespace(fail=lambda job, message: JobStatus.QUEUED),
        sources=SimpleNamespace(get=get),
    )
    with caplog.at_level(logging.INFO):
        record_failure(JOB, error, metastore)
    [record] = caplog.records
    return record


def test_a_database_that_is_down_is_one_line_with_the_source(caplog):
    record = _failure(caplog, DatabaseUnreachableError("refused"), "shop")
    text = record.getMessage()
    assert "Job 7 describe_table for public.orders of source 'shop' failed" in text
    assert "refused" in text and not record.exc_info


def test_a_surprise_keeps_its_details(caplog):
    record = _failure(caplog, KeyError("odd"))
    assert "source 3 (deleted)" in record.getMessage()
    assert record.exc_info


def test_each_attempt_to_connect_is_not_a_line():
    for config in (_config("info"), server_log_config("info")):
        assert config["loggers"]["psycopg.pool"]["level"] == "ERROR"
