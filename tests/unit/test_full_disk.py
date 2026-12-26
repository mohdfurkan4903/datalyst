"""A full disk is never blamed on the file that was being saved."""

import errno
import sys

import duckdb
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException

from datalyst.api.errors import install_error_handlers
from datalyst.connectors.files import worker
from datalyst.connectors.files.csv_files import csv_importer
from datalyst.connectors.files.csv_files.csv_importer import import_csv
from datalyst.core import disk
from datalyst.core.exceptions import ConfigurationError, DiskFullError
from datalyst.services.public_errors import public_message, status_for

DUCKDB_SAYS = 'IO Error: Could not write file "a.parquet": No space left on device'


def no_space() -> OSError:
    return OSError(errno.ENOSPC, "No space left on device")


def test_it_is_seen_behind_another_error():
    try:
        try:
            raise duckdb.IOException(DUCKDB_SAYS)
        except duckdb.Error as e:
            raise ConfigurationError("Could not read it") from e
    except ConfigurationError as e:
        assert disk.is_full(e)
    assert disk.is_full(no_space())
    assert not disk.is_full(OSError(errno.ENOENT, "No such file"))
    assert not disk.is_full(ConfigurationError("Could not read it"))


def test_a_csv_file_is_not_tried_in_other_ways(tmp_path, monkeypatch):
    tries = []

    def no_room(*_):
        tries.append(1)
        raise duckdb.IOException(DUCKDB_SAYS)

    monkeypatch.setattr(csv_importer, "find_layout", no_room)
    source = tmp_path / "a.csv"
    source.write_text("a,b\n1,2\n")
    with pytest.raises(duckdb.IOException):
        import_csv(source, "a", "a.csv", tmp_path / "out")
    assert len(tries) == 1


@pytest.mark.parametrize("error", [no_space(), duckdb.IOException(DUCKDB_SAYS)])
def test_the_locked_reader_says_so(tmp_path, monkeypatch, error):
    def no_room(*_):
        raise error

    monkeypatch.setattr(worker, "_read", no_room)
    monkeypatch.setattr(worker.isolated, "limit", lambda *_, **__: None)
    monkeypatch.setattr(sys, "stdin", type("In", (), {"read": lambda _: "{}"})())
    with pytest.raises(SystemExit) as ended:
        worker.main([str(tmp_path), str(tmp_path)], None)
    assert ended.value.code == worker.DISK_FULL_CODE


def test_the_server_learns_it_from_the_reader(tmp_path, monkeypatch):
    done = worker.subprocess.CompletedProcess("x", worker.DISK_FULL_CODE, b"", b"")
    monkeypatch.setattr(worker.isolated, "run", lambda *_: done)
    with pytest.raises(DiskFullError) as raised:
        worker.read_file(tmp_path / "a.csv", "a.csv", tmp_path / "out")
    assert status_for(raised.value) == 507
    assert "no disk space left" in public_message(raised.value)


@pytest.mark.parametrize("while_arriving", [False, True])
def test_people_and_the_log_are_told(caplog, while_arriving):
    app = FastAPI()
    install_error_handlers(app)

    @app.post("/files")
    def upload():
        if while_arriving:  # as the framework reports a body it couldn't store
            raise HTTPException(400, "There was an error parsing") from no_space()
        raise no_space()

    answer = TestClient(app, raise_server_exceptions=False).post("/files")
    assert answer.status_code == 507
    assert "no disk space left" in answer.json()["error"]["message"]
    assert "the disk is full" in caplog.text
