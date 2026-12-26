"""The log lines of the commands, and the reference that leads to them."""

import logging
import os
import subprocess
import sys

import httpx
import httpx2
import pytest
from mcp.server import streamable_http
from typer.testing import CliRunner

from datalyst import telemetry
from datalyst.cli import app
from datalyst.cli.logs import LineFormatter, LogLevel, server_log_config
from ui.client.server import _error

# What a process of the server does first: the log, then the app with its MCP server.
SERVER_PROCESS = """
import logging, uvicorn
from datalyst.api import create_app
from datalyst.cli.logs import LogLevel, server_log_config
uvicorn.Config("x", log_config=server_log_config(LogLevel.ERROR), log_level="error")
create_app()
long = "/api/sources/1/ask " * 10
logging.getLogger("datalyst.api").warning("not at this level")
logging.getLogger("psycopg.pool").warning("nor this, though psycopg chose its own")
logging.getLogger("datalyst.api").error("%s", long)
"""


def test_every_server_process_writes_plain_lines_at_the_chosen_level():
    env = {**os.environ, "DATALYST_SECRET_KEY": "k" * 32}
    done = subprocess.run(
        [sys.executable, "-c", SERVER_PROCESS],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )
    [line] = done.stderr.splitlines()
    assert " ERROR datalyst.api: " in line
    assert line.endswith("/api/sources/1/ask " * 10)


def test_a_line_about_a_request_ends_with_its_reference():
    try:
        raise ValueError("boom")
    except ValueError:
        problem = sys.exc_info()
    record = logging.LogRecord("a", logging.ERROR, "a.py", 1, "It failed", (), problem)
    assert " id=" not in LineFormatter().format(record)
    token = telemetry.request_id.set("5f0c")
    try:
        first, *rest = LineFormatter().format(record).splitlines()
    finally:
        telemetry.request_id.reset(token)
    assert first.endswith("It failed id=5f0c")
    assert rest[-1] == "ValueError: boom"


def test_the_servers_own_lines_are_kept():
    loggers = server_log_config(LogLevel.INFO)["loggers"]
    assert {"uvicorn", "uvicorn.access"} <= set(loggers)


def test_an_unknown_level_is_refused_in_a_sentence():
    result = CliRunner().invoke(app, ["worker", "--log-level", "loud"])
    assert result.exit_code == 2
    assert "Traceback" not in result.output and "'loud'" in result.output


@pytest.mark.parametrize(("status", "shown"), [(502, True), (404, False)])
def test_the_web_app_shows_the_reference_of_a_failure(status, shown):
    error = {"type": "X", "message": "It failed.", "reference": "5f0c"}
    told = _error(httpx.Response(status, json={"error": error})).message
    assert told == ("It failed. Reference: 5f0c" if shown else "It failed.")


def test_each_ai_call_and_mcp_call_does_not_get_a_line():
    levels = server_log_config(LogLevel.INFO)["loggers"]
    # The names the libraries log under: another one would bring the lines back.
    for library in (httpx._client, httpx2._client, streamable_http):
        assert levels[library.logger.name]["level"] == "WARNING"
