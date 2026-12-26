"""How the commands write their log: the same plain lines in every process."""

import logging.config
from copy import deepcopy
from enum import StrEnum
from typing import Any

from datalyst import telemetry


class LogLevel(StrEnum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class LineFormatter(logging.Formatter):
    """Adds the id of the request, which is the reference in its error message."""

    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)s %(name)s: %(message)s")

    def formatMessage(self, record: logging.LogRecord) -> str:
        line = super().formatMessage(record)
        request_id = telemetry.request_id.get()
        return f"{line} id={request_id}" if request_id else line


def configure_logging(level: LogLevel) -> None:
    logging.config.dictConfig(_config(level))


def server_log_config(level: LogLevel) -> dict[str, Any]:
    """For uvicorn, which sets it up again in each of its processes."""
    from uvicorn.config import LOGGING_CONFIG

    ours, config = _config(level), deepcopy(LOGGING_CONFIG)
    for part in ("formatters", "handlers"):
        config[part].update(ours[part])
    config["loggers"].update(ours["loggers"])
    return {**config, "root": ours["root"]}


def _config(level: LogLevel) -> dict[str, Any]:
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {"lines": {"()": LineFormatter}},
        # Its default is stderr: stdout is for what a command answers.
        "handlers": {
            "lines": {
                "class": "logging.StreamHandler",
                "formatter": "lines",
                # Here too: a library such as psycopg sets a level of its own.
                "level": level.upper(),
            }
        },
        # It warns at every attempt to reach a database that is down, which Datalyst
        # itself says once.
        "loggers": {
            "psycopg.pool": {"level": "ERROR"},
            # A line for each call of the AI model, and for each end of an MCP call.
            "httpx": {"level": "WARNING"},
            "httpx2": {"level": "WARNING"},  # what the OpenAI client uses
            "mcp.server.streamable_http": {"level": "WARNING"},
        },
        "root": {"level": level.upper(), "handlers": ["lines"]},
    }
