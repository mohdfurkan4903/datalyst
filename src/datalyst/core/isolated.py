"""Runs the reading of a file from outside in a process of its own.

Files are only ever read, never run. But the libraries that read them are large, and
one made to exploit a mistake in them could take over the process that opens it. So
that process has none of Datalyst's keys or addresses, can't use the network, start
programs or open other files (sandbox.py), and ends when it takes too long. Whatever it
does to itself, the server goes on."""

import contextlib
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import IO

from datalyst.core import sandbox

logger = logging.getLogger(__name__)

MOST_BYTES = 512 * 1024**2  # of an answer
STARTER = "datalyst.core.isolated_process"
REFUSED = 3  # the exit code when the file was refused with a reason
# What programs need to run at all. Everything else stays here: whoever set up the
# server may keep secrets under any name.
_NEEDED = re.compile(
    r"PATH|HOME|USER|LOGNAME|SHELL|LANG|LC_\w+|TZ|TMPDIR|TEMP|TMP|SYSTEMROOT"
    r"|VIRTUAL_ENV|PYTHON\w+|LD_LIBRARY_PATH|DYLD_\w+|\w+_NUM_THREADS"
)

# Else every thread and core sets memory aside, which counts towards the limit.
_SMALL = {"MALLOC_ARENA_MAX": "2", "OPENBLAS_NUM_THREADS": "1"}


def harmless_environment() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if _NEEDED.fullmatch(k.upper())}


def _start(
    module: str, args: list[str], scratch: str, **pipes: int
) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        # -P: modules never come from the folder the server was started in.
        [sys.executable, "-P", "-m", STARTER, module, *args],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env=harmless_environment() | {"TMPDIR": scratch} | _SMALL,
        **pipes,
    )


def run(
    module: str, args: list[str], options: dict, seconds: float
) -> subprocess.CompletedProcess[bytes]:
    """Runs ``main(arguments, answers)`` of a module of ours, which reads ``options``
    as JSON from its input and writes its answer to ``answers``. Raises
    ``subprocess.TimeoutExpired``, after ending it, when it takes too long."""
    with (
        tempfile.TemporaryDirectory(prefix="datalyst-") as scratch,
        _start(module, args, scratch, stderr=subprocess.PIPE) as process,
        ThreadPoolExecutor(1) as pool,
    ):
        late = threading.Event()
        timer = threading.Timer(seconds, _end, (process, late))
        timer.start()
        try:
            errors = pool.submit(_last, process.stderr)
            with contextlib.suppress(BrokenPipeError):
                process.stdin.write(json.dumps(options).encode())
                process.stdin.close()
            answer = process.stdout.read(MOST_BYTES + 1)
            if len(answer) > MOST_BYTES:  # to fill the server's memory
                process.kill()
            process.wait()
        except BaseException:
            process.kill()
            raise
        finally:
            timer.cancel()
        if late.is_set():
            raise subprocess.TimeoutExpired(module, seconds)
        return subprocess.CompletedProcess(
            module, process.returncode, answer, errors.result()
        )


def _end(process: subprocess.Popen[bytes], late: threading.Event) -> None:
    late.set()
    process.kill()


def _last(stream: IO[bytes]) -> bytes:
    kept = b""
    while chunk := stream.read(65536):
        kept = (kept + chunk)[-65536:]
    return kept


class HelperEndedError(Exception):
    def __init__(self, late: bool) -> None:
        super().__init__("too late" if late else "ended")
        self.late = late


class Helper:
    """A process that answers one question after the other, each a line of JSON. What
    it says is only ever taken as data."""

    def __init__(self, module: str, setup: dict) -> None:
        self._scratch = tempfile.TemporaryDirectory(prefix="datalyst-")
        self._process = _start(
            module, [], self._scratch.name, stderr=subprocess.DEVNULL
        )
        self._setup: dict | None = setup

    def ask(self, question: dict, seconds: float) -> dict:
        """Raises ``HelperEndedError`` when there is no answer; the helper is over then."""
        late = threading.Event()
        timer = threading.Timer(seconds, _end, (self._process, late))
        timer.start()
        try:
            for line in (self._setup, question):
                if line is not None:
                    self._process.stdin.write(json.dumps(line).encode() + b"\n")
            self._setup = None
            self._process.stdin.flush()
            line = self._process.stdout.readline(MOST_BYTES)
            answer = json.loads(line) if line.endswith(b"\n") else None
        except (OSError, ValueError, RecursionError):
            answer = None
        except BaseException:
            self.end()
            raise
        finally:
            timer.cancel()
        if late.is_set() or not isinstance(answer, dict):
            self.end()
            raise HelperEndedError(late.is_set())
        return answer

    def end(self) -> None:
        self._process.kill()
        self._process.wait()
        with contextlib.suppress(OSError):  # what was not sent yet
            self._process.stdin.close()
        self._process.stdout.close()
        self._scratch.cleanup()


def places(errors: bytes) -> list[tuple[str, str]]:
    """Where it failed, without the rest: that may hold what the file says."""
    return re.findall(
        r'File ".*?(\w+\.py)", line (\d+)', errors.decode("utf-8", "replace")
    )


def limit(
    memory_bytes: int, read: Iterable[Path | str], write: Iterable[Path | str] = ()
) -> None:
    """Called in the process itself, before the file is opened."""
    with contextlib.suppress(ImportError):
        import resource

        # A crash must not leave a copy of the data on the disk. macOS refuses the
        # limit of the memory.
        wanted = {resource.RLIMIT_CORE: 0, resource.RLIMIT_AS: memory_bytes}
        for kind, most in wanted.items():
            with contextlib.suppress(ValueError, OSError):
                resource.setrlimit(kind, (most, most))
    sandbox.lock(read, [tempfile.gettempdir(), *write])


def protect_server() -> None:
    """Called by the server itself when it starts. On Linux, programs of the same user
    can otherwise look up each other's environment and memory, so also the keys."""
    if sys.platform != "linux":
        return
    if missing := sandbox.missing():
        logger.warning(
            "This system can't keep a process that reads a file from: %s. A Linux "
            "kernel from 5.13 on can.",
            "; ".join(missing),
        )
    import ctypes

    with contextlib.suppress(OSError, AttributeError):
        sandbox.prctl(ctypes.CDLL(None), 4)  # PR_SET_DUMPABLE
